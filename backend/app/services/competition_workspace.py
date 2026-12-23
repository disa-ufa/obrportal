"""Profile-scoped competition workspace. All writes serialize Competition -> Users.

Reuse the qualified C42 draft repository and existing consent/material validators.
No fallback credentials, fake frontend data, automatic privilege escalation or seed.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit
from uuid import uuid4, uuid5, NAMESPACE_URL
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import HTTPException
from sqlalchemy import select, text, func

from app.core.config import settings
from app.models.competition import Competition, CompetitionApplication
from app.models.competition_audit import CompetitionApplicationConsent, CompetitionApplicationEvent
from app.models.competition_consent_revision import CompetitionConsentRevision
from app.models.competition_material import CompetitionMaterial, CompetitionMaterialVersion, CompetitionSubmissionMaterial
from app.models.user import User
from app.services.competition_application_rules import assert_can_submit
from app.services.competition_intake import intake_open
from app.services.competition_consent_rules import (ACCEPTANCE_METHOD, validate_presentable_revision,
    validate_existing_acceptance, validate_acceptance_audit)
from app.services.competition_draft_writer_c42d import (
    save_draft, load_submitted_registration,
)
from app.services.competition_material_operations import validate_upload_request, MaterialUploadPolicy, detect_content
from app.services.competition_material_rules import assert_material_transition, validate_snapshot_links
from app.services.competition_setup_c43 import initialize_distant_teacher

COMMITTEE = 'competition_committee'
PARTICIPANT = 'competition_participant'
EXPERT = 'competition_expert'
ROLES = {COMMITTEE, PARTICIPANT, EXPERT}
TRANSITIONS = {'draft': {'registration', 'archived'}, 'registration': {'review'},
               'review': {'registration', 'final'}, 'final': {'closed'}, 'closed': {'archived'}, 'archived': set()}
REGULATION_CRITERIA = [
    {'code': 'regulation_compliance', 'label': 'Соответствует требованиям, представленным в Положении о Конкурсе', 'max': 5},
    {'code': 'novelty', 'label': 'Имеет новизну', 'max': 5},
    {'code': 'innovation_advantage', 'label': 'Показывает преимущество новации', 'max': 5},
    {'code': 'methodological_problem', 'label': 'Решает методические проблемы, над которыми работает педагог', 'max': 5},
    {'code': 'curriculum_compliance', 'label': 'Не противоречит учебным программам', 'max': 5},
]
LEGACY_OPERATIONAL_CRITERIA = [
    {'code': 'clarity', 'label': 'Ясность', 'max': 10},
    {'code': 'method', 'label': 'Методика', 'max': 10},
    {'code': 'presentation', 'label': 'Представление', 'max': 10},
]
RESULT_METHODS = {True: 'local-demo-mean-v1', False: 'competition-mean-v1'}


def result_method(synthetic):
    if type(synthetic) is not bool:
        fail(409, 'results.profile_invalid')
    return RESULT_METHODS[synthetic]


def operational_score_maximum(criteria, error='results.operational_criteria_mismatch'):
    if criteria not in (REGULATION_CRITERIA, LEGACY_OPERATIONAL_CRITERIA):
        fail(409, error)
    return sum(criterion['max'] for criterion in criteria)


def validate_result_snapshot(snapshot, synthetic, criteria=None):
    if snapshot is None:
        return
    if (not isinstance(snapshot, dict) or snapshot.get('synthetic') is not synthetic
            or snapshot.get('method') != result_method(synthetic)
            or not isinstance(snapshot.get('rows'), list)):
        fail(409, 'results.invalid_published_snapshot')
    maximum = None if synthetic else operational_score_maximum(criteria)
    ids=set(); codes=set()
    for item in snapshot['rows']:
        if (not isinstance(item, dict) or not isinstance(item.get('application_id'), str)
                or item['application_id'] in ids
                or item.get('work_code') != 'work-'+hashlib.sha256(item['application_id'].encode()).hexdigest()[:12]
                or item['work_code'] in codes
                or not isinstance(item.get('score'), str)
                or not re.fullmatch(r'[0-9]+[.][0-9]{2}', item['score'])
                or (maximum is not None and Decimal(item['score']) > maximum)
                or type(item.get('rank')) is not int or item['rank'] < 1):
            fail(409, 'results.invalid_published_snapshot')
        ids.add(item['application_id']); codes.add(item['work_code'])
    if synthetic is False:
        if not ids:fail(409, 'results.invalid_published_snapshot')
        ranked=Workspace._rank_result_rows([dict(x) for x in snapshot['rows']])
        if ranked != snapshot['rows']:fail(409, 'results.invalid_published_snapshot')


DEMO_CONSENT = ('ТЕСТОВОЕ СОГЛАСИЕ ДЛЯ ЛОКАЛЬНОЙ ДЕМОНСТРАЦИИ. '
                'Не является юридически утверждённым документом. '
                'Разрешаю обработку исключительно синтетических данных тестового конкурса.')
POLICY = MaterialUploadPolicy(frozenset({'demonstration'}), frozenset({'text/plain'}),
                              1024*1024, 5, 5*1024*1024, 5)


def fail(status, code):
    raise HTTPException(status, code)


def jsonable(value):
    return json.loads(json.dumps(value, default=lambda x: x.isoformat() if isinstance(x, datetime) else str(x), ensure_ascii=False))


def fingerprint(value):
    return hashlib.sha256(json.dumps(jsonable(value), sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()).hexdigest()


def validate_configuration(value):
    title = value.get('title', '').strip()
    if not 1 <= len(title) <= 512:
        fail(422, 'competition.title_required')
    try:
        ZoneInfo(value['timezone'])
    except (ZoneInfoNotFoundError, KeyError, TypeError):
        fail(422, 'competition.invalid_timezone')
    start, end = value.get('applications_open_at'), value.get('applications_close_at')
    if (start is None) != (end is None):
        fail(422, 'competition.both_dates_required')
    if start is not None and (start.tzinfo is None or end.tzinfo is None or start >= end):
        fail(422, 'competition.invalid_period')
    return dict(title=title, timezone=value['timezone'], applications_open_at=start, applications_close_at=end)


async def rows(session, sql, **params):
    return [dict(r) for r in (await session.execute(text(sql), params)).mappings()]


async def runtime_profile(session):
    import hmac
    from app.services.competition_runtime_profile import configured_profile

    profile = configured_profile(settings)

    if profile is None:
        return None

    marker = getattr(settings, "competition_workspace_marker", None)

    if not marker:
        return None

    secret = marker.get_secret_value()

    if not secret:
        return None

    expected = hashlib.sha256(secret.encode()).hexdigest()

    contract = await rows(
        session,
        "SELECT profile,marker_sha256,"
        "database_name=current_database() AS database_matches "
        "FROM competition_runtime_contract WHERE id=1",
    )

    if len(contract) != 1:
        return None

    row = contract[0]
    marker_hash = row["marker_sha256"]

    if (
        row["profile"] != profile
        or row["database_matches"] is not True
        or not isinstance(marker_hash, str)
    ):
        return None

    if not hmac.compare_digest(
        marker_hash.encode("utf-8"),
        expected.encode("ascii"),
    ):
        return None

    return profile


async def enabled(session):
    return await runtime_profile(session) is not None


class Workspace:
    def __init__(self, session, actor_id, slug):
        self.s = session
        self.actor_id = actor_id
        self.slug = slug
        self.c = self.user = self.config = None
        self._read_only = False

    async def open(self, *, write=False, allow_missing=False, read_only=False):
        if write and read_only:
            raise ValueError("conflicting workspace modes")
        self._read_only = read_only
        profile = await runtime_profile(self.s)
        self._runtime_profile = profile
        if profile is None:
            fail(503, 'competition.workspace_not_enabled')
        await self.s.execute(text("SET LOCAL lock_timeout='3s'"))
        await self.s.execute(text("SET LOCAL statement_timeout='30s'"))
        q = select(Competition).where(Competition.slug==self.slug).execution_options(populate_existing=True)
        if write:
            q=q.with_for_update()
        self.c=(await self.s.execute(q)).scalar_one_or_none()
        if not self.c and not allow_missing:
            fail(404, 'competition.not_configured')
        u=select(User).where(User.id==self.actor_id).execution_options(populate_existing=True)
        if write:
            u=u.with_for_update()
        self.user=(await self.s.execute(u)).scalar_one_or_none()
        if not self.user or not self.user.is_active or not self.user.is_email_verified:
            fail(403, 'competition.active_verified_account_required')
        if self.c:
            r=await rows(self.s,'SELECT * FROM competition_workspace_settings WHERE competition_id=:cid'+(' FOR UPDATE' if write else ''),cid=self.c.id)
            from app.services.competition_runtime_profile import workspace_matches_profile
            if not r or not workspace_matches_profile(profile, r[0]['synthetic']):
                fail(409, 'competition.local_profile_missing')
            self.config=r[0]
        return self

    async def has(self, role, user_id=None):
        uid=user_id or self.actor_id
        r=await rows(self.s,"""SELECT 1 FROM competition_memberships m
JOIN user_roles ur ON ur.user_id=m.user_id AND ur.organization_id IS NULL
JOIN roles r ON r.id=ur.role_id AND r.code=m.role_code
JOIN users u ON u.id=m.user_id
WHERE m.competition_id=:cid AND m.user_id=:uid AND m.role_code=:role AND m.state='approved'
AND m.verified_by_user_id IS NOT NULL AND m.verified_by_user_id<>m.user_id
AND m.verified_at<=clock_timestamp() AND m.revoked_at IS NULL AND u.is_active AND u.is_email_verified""",
                     cid=self.c.id,uid=uid,role=role)
        return bool(r)

    async def require(self, role):
        if not await self.has(role):
            fail(403, 'competition.scoped_role_required')

    async def registration(self):
        now=(await self.s.execute(select(func.clock_timestamp()))).scalar_one()
        if not intake_open(self.config.get('applications_enabled'), self.c.status,
                           self.c.applications_open_at, self.c.applications_close_at, now):
            fail(409, 'competition.registration_closed')

    def view_config(self):
        return jsonable({k:getattr(self.c,k) for k in ('id','slug','title','status','timezone','applications_open_at','applications_close_at','active_consent_revision_id')} | {
            'version':self.config['version'],'synthetic':self.config['synthetic'],'criteria':self.config['criteria'],
            'applications_enabled':self.config.get('applications_enabled') is True,
            'allowed_transitions':sorted(TRANSITIONS[self.c.status])})

    async def replay(self, key, kind, payload):
        if not isinstance(key,str) or not re.fullmatch(r'[A-Za-z0-9._:-]{16,128}',key):
            fail(422,'competition.idempotency_key_required')
        sha=fingerprint({'kind':kind,'payload':payload})
        old=await rows(self.s,'SELECT request_sha256,response FROM competition_workflow_events WHERE competition_id=:cid AND actor_user_id=:uid AND idempotency_key=:key',cid=self.c.id,uid=self.actor_id,key=key)
        if old:
            if old[0]['request_sha256']!=sha:
                fail(409,'competition.idempotency_conflict')
            return old[0]['response']
        return None

    async def event(self,key,kind,payload,response,*,subject=None,before=None,after=None):
        await self.s.execute(text('''INSERT INTO competition_workflow_events
(id,competition_id,actor_user_id,kind,subject_id,before_snapshot,after_snapshot,response,idempotency_key,request_sha256)
VALUES(:id,:cid,:uid,:kind,:subject,CAST(:before AS jsonb),CAST(:after AS jsonb),CAST(:response AS jsonb),:key,:sha)'''),
            dict(id=str(uuid4()),cid=self.c.id,uid=self.actor_id,kind=kind,subject=subject,
                 before=json.dumps(jsonable(before)),after=json.dumps(jsonable(after)),response=json.dumps(jsonable(response)),key=key,
                 sha=fingerprint({'kind':kind,'payload':payload})))
        return response


    async def own_registration_form(self, membership):
        if membership is None:
            return None

        forms = await rows(self.s, """
            SELECT
                membership_id,
                last_name,
                first_name,
                middle_name,
                email,
                accepted_at,
                phone,
                municipality,
                organization_name,
                position,
                submitted_at
            FROM public.competition_registration_intents
            WHERE competition_id = :cid
              AND user_id = :uid
              AND status = 'submitted'
            LIMIT 2
        """, cid=self.c.id, uid=self.actor_id)

        if len(forms) != 1:
            return None

        form = forms[0]

        if (
            str(form["membership_id"]) != str(membership["id"])
            or form["submitted_at"] is None
        ):
            return None

        return {
            "full_name": " ".join(
                value.strip()
                for value in (
                    form["last_name"],
                    form["first_name"],
                    form["middle_name"],
                )
                if isinstance(value, str) and value.strip()
            ),
            "email": form["email"],
            "accepted_at": form["accepted_at"],
            "phone": form["phone"],
            "municipality": form["municipality"],
            "organization_name": form["organization_name"],
            "position": form["position"],
            "submitted_at": form["submitted_at"],
        }

    async def overview(self):
        roles=[r for r in sorted(ROLES) if await self.has(r)]
        own=await rows(self.s,'SELECT id,role_code,state,version FROM competition_memberships WHERE competition_id=:cid AND user_id=:uid ORDER BY role_code',cid=self.c.id,uid=self.actor_id)
        participant = next((m for m in own if m['role_code'] == PARTICIPANT), None)
        registration_form = await self.own_registration_form(participant)
        configuration = self.view_config()
        configuration['evaluated_at'] = jsonable((await self.s.execute(select(func.clock_timestamp()))).scalar_one())
        return {'configuration':configuration,'roles':roles,'memberships':own,
                'registration_form':registration_form,
                'can_manage':COMMITTEE in roles,'can_participate':PARTICIPANT in roles,'can_assess':EXPERT in roles,
                'notice':'Тестовый локальный конкурс. Согласие, критерии и результаты — демонстрационные.' if self.config['synthetic'] else ''}

    async def create(self,payload,key):
        profile=getattr(self, '_runtime_profile', None)
        if profile not in ('full-local-v1','full-operational-v1'):
            fail(409, 'competition.workspace_not_enabled')
        synthetic=profile=='full-local-v1'
        if not synthetic and self.slug!='distant-teacher':
            fail(409, 'competition.operational_slug_not_qualified')
        criteria=REGULATION_CRITERIA
        grant=await rows(self.s,'SELECT reviewer_user_id FROM competition_operator_grants WHERE user_id=:uid AND can_create',uid=self.actor_id)
        global_role=await rows(self.s,'SELECT 1 FROM user_roles ur JOIN roles r ON r.id=ur.role_id WHERE ur.user_id=:uid AND ur.organization_id IS NULL AND r.code=:role',uid=self.actor_id,role=COMMITTEE)
        if not grant or not global_role:fail(403,'competition.controlled_operator_grant_required')
        if self.c:
            await self.require(COMMITTEE)
            previous=await self.replay(key,'competition_create',payload)
            if previous is not None:return previous
            fail(409,'competition.slug_exists')
        if not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,119}',self.slug):fail(422,'competition.invalid_slug')
        fields=validate_configuration(payload)
        if self.slug=='distant-teacher':
            result=await initialize_distant_teacher(self.s)
            if not synthetic and result.get('created') is not True:fail(409,'competition.operational_requires_fresh_workspace')
            self.c=(await self.s.execute(select(Competition).where(Competition.id==result['id']))).scalar_one()
            for k,v in fields.items():setattr(self.c,k,v)
        else:
            self.c=Competition(slug=self.slug,status='draft',**fields);self.s.add(self.c);await self.s.flush()
        await self.s.execute(text('INSERT INTO competition_workspace_settings(competition_id,version,synthetic,criteria) VALUES(:cid,1,:synthetic,CAST(:criteria AS jsonb))'),dict(cid=self.c.id,synthetic=synthetic,criteria=json.dumps(criteria)))
        self.config={'version':1,'synthetic':synthetic,'criteria':criteria,'published_results':None,'applications_enabled':False}
        mid=str(uuid4());reviewer=grant[0]['reviewer_user_id']
        # This explicit maintenance-issued create grant includes advance approval
        # of creator authority. It is not inferred from global admin or caller input.
        await self.s.execute(text('''INSERT INTO competition_memberships(id,created_at,updated_at,competition_id,user_id,role_code,state,requested_by_user_id,requested_at,version)
VALUES(:id,clock_timestamp(),clock_timestamp(),:cid,:uid,:role,'pending',:uid,clock_timestamp(),1)'''),dict(id=mid,cid=self.c.id,uid=self.actor_id,role=COMMITTEE))
        await self.member_event(mid,self.actor_id,'requested',None,'pending',1,'controlled operator bootstrap')
        await self.s.execute(text("UPDATE competition_memberships SET state='approved',verified_by_user_id=:reviewer,verified_at=clock_timestamp(),version=2,updated_at=clock_timestamp() WHERE id=:id"),dict(reviewer=reviewer,id=mid))
        actor=self.actor_id
        self.actor_id=reviewer
        try:await self.member_event(mid,actor,'approved','pending','approved',2,'maintenance-issued create grant')
        finally:self.actor_id=actor
        await self.s.flush()
        return await self.event(key,'competition_create',payload,self.view_config(),subject=self.c.id)

    async def configure(self,payload,key):
        await self.require(COMMITTEE)
        old=await self.replay(key,'configuration',payload)
        if old is not None:return old
        if self.config['version']!=payload['expected_version'] or self.c.status in ('closed','archived'):
            fail(409,'competition.configuration_version_or_closed')
        target=payload['status'];current=self.c.status
        if target!=current and target not in TRANSITIONS[current]:
            fail(409,'competition.invalid_transition')
        fields=validate_configuration(payload)
        enabled_before = self.config.get('applications_enabled') is True
        enabled_after = payload.get('applications_enabled', enabled_before)
        if type(enabled_after) is not bool:
            fail(422, 'competition.invalid_intake_switch')
        if current != 'draft' and any(getattr(self.c,k)!=fields[k] for k in ('title','timezone')):
            fail(409,'competition.settings_frozen_after_open')
        if current not in ('draft','registration','review') and (
            enabled_before != enabled_after or any(getattr(self.c,k)!=v for k,v in fields.items())
        ):
            fail(409,'competition.settings_frozen_after_open')
        if (enabled_after or target in ('registration','review')) and fields['applications_open_at'] is None:
            fail(409,'competition.period_and_consent_required')
        needs_open_validation = target in ('registration','review') and (enabled_after or (target=='registration' and target!=current))
        if self.config['synthetic'] is False and (enabled_after or target in ('registration','review')):
            # WF-2C15B qualifies draft setup and scoring only. The existing
            # upload/dispatch pipeline is still local-only. Fail closed.
            fail(409, 'competition.operational_material_pipeline_not_qualified')
        if needs_open_validation and (not fields['applications_open_at'] or not self.c.active_consent_revision_id):
            fail(409,'competition.period_and_consent_required')
        if needs_open_validation and self.config['synthetic'] is False:
            from app.services import competition_registration as registration

            # Validate the consent used during application submission.
            await self.revision()

            # Separately validate the exact registration document pair.
            config = await registration.one(
                self.s,
                '''
                    SELECT
                        id,
                        active_rules_revision_id,
                        active_registration_consent_revision_id
                    FROM public.competitions
                    WHERE id=:cid
                ''',
                cid=self.c.id,
            )

            if config is None:
                fail(409, 'competition.registration_documents_unavailable')

            config = dict(config, synthetic=False)

            rules = await registration.current_rules(self.s, config)

            if rules is None:
                fail(409, 'competition.registration_documents_unavailable')

            documents = await registration.current_documents(
                self.s, config, rules
            )

            if documents is None:
                fail(409, 'competition.registration_documents_unavailable')
        if current == 'review' and target == 'registration':
            if self.config['published_results'] is not None:
                fail(409, 'competition.invalid_transition')
        if target=='final':
            now = (await self.s.execute(select(func.clock_timestamp()))).scalar_one()
            if (intake_open(enabled_before, current, self.c.applications_open_at, self.c.applications_close_at, now)
                    or intake_open(enabled_after, current, fields['applications_open_at'], fields['applications_close_at'], now)):
                fail(409, 'competition.intake_must_be_closed')
            pending=await rows(self.s,"""SELECT a.id FROM competition_applications a WHERE a.competition_id=:cid
AND (a.status IN ('submitted','under_review') OR (a.status='admitted' AND (NOT EXISTS(SELECT 1 FROM competition_jury_assignments j WHERE j.application_id=a.id)
OR EXISTS(SELECT 1 FROM competition_jury_assignments j WHERE j.application_id=a.id AND NOT j.finalized)))) LIMIT 1""",cid=self.c.id)
            if pending:fail(409,'competition.reviews_incomplete')
        if target=='closed' and self.config['published_results'] is None:
            fail(409,'competition.publish_results_first')
        before=self.view_config()
        for k,v in fields.items():setattr(self.c,k,v)
        self.c.status=target
        await self.s.flush()
        # Final stages cannot carry an armed intake into later use.
        if target in ('final','closed','archived'):
            enabled_after = False
        await self.s.execute(text('UPDATE competition_workspace_settings SET applications_enabled=:enabled,version=version+1,updated_at=clock_timestamp() WHERE competition_id=:cid'),{'cid':self.c.id,'enabled':enabled_after})
        self.config['applications_enabled'] = enabled_after
        self.config['version']+=1
        response=self.view_config()
        return await self.event(key,'configuration',payload,response,before=before,after=response)

    async def request_membership(self,role,key):
        if role != PARTICIPANT:fail(403,'membership.staff_self_request_forbidden')
        return await self._request_pending_membership(role,key)

    async def request_expert_registration(self,key):
        # Not a public membership endpoint. Registration service only.
        if self.slug != 'distant-teacher' or not key.startswith('registration-intent-'):
            fail(403,'membership.staff_self_request_forbidden')
        return await self._request_pending_membership(EXPERT,key)

    async def _request_pending_membership(self,role,key):
        if role not in (PARTICIPANT, EXPERT):fail(403,'membership.staff_self_request_forbidden')
        payload={'role':role};old=await self.replay(key,'membership_request',payload)
        if old is not None:return old
        await self.registration()
        exists=await rows(self.s,'SELECT id,state FROM competition_memberships WHERE competition_id=:cid AND user_id=:uid AND role_code=:role',cid=self.c.id,uid=self.actor_id,role=role)
        if exists:fail(409,'membership.exists_reopen_not_allowed')
        mid=str(uuid4())
        await self.s.execute(text('''INSERT INTO competition_memberships(id,created_at,updated_at,competition_id,user_id,role_code,state,requested_by_user_id,requested_at,version)
VALUES(:id,clock_timestamp(),clock_timestamp(),:cid,:uid,:role,'pending',:uid,clock_timestamp(),1)'''),dict(id=mid,cid=self.c.id,uid=self.actor_id,role=role))
        await self.member_event(mid,self.actor_id,'requested',None,'pending',1,None)
        return await self.event(key,'membership_request',payload,{'id':mid,'state':'pending','version':1},subject=mid)

    async def member_event(self,mid,uid,kind,previous,state,version,reason):
        await self.s.execute(text('''INSERT INTO competition_membership_events(id,membership_id,competition_id,user_id,actor_user_id,event_type,previous_state,new_state,membership_version,occurred_at,reason)
VALUES(:id,:mid,:cid,:uid,:actor,:kind,:previous,:state,:version,clock_timestamp(),:reason)'''),
            dict(id=str(uuid4()),mid=mid,cid=self.c.id,uid=uid,actor=self.actor_id,kind=kind,previous=previous,state=state,version=version,reason=reason))

    async def expert_candidates(self,q):
        await self.require(COMMITTEE)
        q=q.strip()
        if not 2 <= len(q) <= 120:
            return []
        return await rows(self.s,'''SELECT u.id AS user_id,u.full_name,u.email
FROM users u
WHERE u.is_active IS TRUE AND u.is_email_verified IS TRUE
AND u.id<>:actor
AND (strpos(lower(coalesce(u.full_name,'')),lower(:q))>0
     OR strpos(lower(u.email),lower(:q))>0)
AND NOT EXISTS (
    SELECT 1 FROM competition_memberships m
    WHERE m.competition_id=:cid AND m.user_id=u.id AND m.role_code=:role
)
ORDER BY u.full_name NULLS LAST,u.email LIMIT 20''',
            actor=self.actor_id,q=q,cid=self.c.id,role=EXPERT)

    async def appoint_expert(self,payload,key):
        await self.require(COMMITTEE)
        uid=payload['user_id']
        reason=payload.get('reason','').strip()
        if uid==self.actor_id:
            fail(403,'membership.self_decision_forbidden')
        evidence={'action':'appoint_expert','user_id':uid,'reason':reason}
        old=await self.replay(key,'membership_decision',evidence)
        if old is not None:
            return old
        if self.c.status not in ('draft','registration','review'):
            fail(409,'membership.appointment_stage_forbidden')
        target=(await self.s.execute(
            select(User).where(User.id==uid).with_for_update()
        )).scalar_one_or_none()
        if target is None:
            fail(404,'membership.target_not_found')
        if not target.is_active or not target.is_email_verified:
            fail(409,'membership.target_inactive')
        existing=await rows(self.s,'''SELECT id,state,version
FROM competition_memberships
WHERE competition_id=:cid AND user_id=:uid AND role_code=:role
FOR UPDATE''',cid=self.c.id,uid=uid,role=EXPERT)
        if existing:
            fail(409,'membership.exists_reopen_not_allowed')
        if not await rows(self.s,'SELECT id FROM roles WHERE code=:role',role=EXPERT):
            fail(409,'membership.global_role_not_configured')
        mid=str(uuid4())
        await self.s.execute(text('''INSERT INTO competition_memberships(
id,created_at,updated_at,competition_id,user_id,role_code,state,
requested_by_user_id,requested_at,verified_by_user_id,verified_at,version)
VALUES(:id,statement_timestamp(),statement_timestamp(),:cid,:uid,:role,
'approved',:actor,statement_timestamp(),:actor,statement_timestamp(),1)'''),
            dict(id=mid,cid=self.c.id,uid=uid,role=EXPERT,actor=self.actor_id))
        await self.s.execute(text('''INSERT INTO user_roles(
id,user_id,role_id,organization_id,created_at,updated_at)
SELECT :id,:uid,r.id,NULL,clock_timestamp(),clock_timestamp()
FROM roles r WHERE r.code=:role
ON CONFLICT (user_id,role_id) WHERE organization_id IS NULL DO NOTHING'''),
            dict(id=str(uuid4()),uid=uid,role=EXPERT))
        await self.member_event(mid,uid,'appointed',None,'approved',1,reason or None)
        response={'id':mid,'state':'approved','version':1}
        return await self.event(
            key,'membership_decision',evidence,response,
            subject=mid,after=response
        )

    async def membership_list(self):
        await self.require(COMMITTEE)
        return await rows(self.s,'''SELECT m.id,m.user_id,m.role_code,m.state,m.version,u.full_name,u.email, EXISTS (
        SELECT 1
        FROM public.competition_registration_intents r
        WHERE r.membership_id = m.id
          AND r.competition_id = m.competition_id
          AND r.user_id = m.user_id
          AND r.status = 'submitted'
          AND r.requested_role = m.role_code
    ) AS has_registration_form
FROM competition_memberships m JOIN users u ON u.id=m.user_id WHERE m.competition_id=:cid ORDER BY m.requested_at,m.id LIMIT 200''',cid=self.c.id)

    async def registration_review_checks(self, mid, uid):
        from hashlib import sha256

        # Compare current account state with the submitted form.
        user_result = await self.s.execute(
            text("""
                SELECT email, is_active, is_email_verified
                FROM public.users
                WHERE id = :uid
            """),
            {"uid": uid},
        )

        user = user_result.mappings().one_or_none()

        result = await self.s.execute(
            text("""
                SELECT
                    r.membership_id,
                    r.competition_id,
                    r.user_id,
                    r.email,
                    r.status,
                    r.accepted_at,
                    r.submitted_at,

                    r.rules_text_sha256,
                    rr.id AS rules_id,
                    rr.content AS rules_content,
                    rr.content_type AS rules_type,
                    rr.content_sha256 AS rules_hash,
                    rr.publication_mode AS rules_mode,
                    rr.document_id AS rules_document_id,
                    rr.approval_document_id AS rules_approval_id,
                    rr.approval_details AS rules_approval_details,

                    r.consent_text_sha256,
                    cr.id AS consent_id,
                    cr.content AS consent_content,
                    cr.content_type AS consent_type,
                    cr.content_sha256 AS consent_hash,
                    cr.publication_mode AS consent_mode,
                    cr.document_id AS consent_document_id,
                    cr.approval_document_id AS consent_approval_id,
                    cr.approval_details AS consent_approval_details

                FROM public.competition_registration_intents r

                LEFT JOIN public.competition_rules_revisions rr
                  ON CAST(rr.id AS text) = r.rules_document_ref
                 AND rr.competition_id = r.competition_id

                LEFT JOIN public.competition_consent_revisions cr
                  ON cr.id = r.consent_revision_id
                 AND cr.competition_id = r.competition_id

                WHERE r.membership_id = :mid
                   OR (
                        r.competition_id = :cid
                    AND r.user_id = :uid
                    AND r.status = 'submitted'
                   )
            """),
            {
                "mid": mid,
                "uid": uid,
                "cid": self.c.id,
            },
        )

        forms = result.mappings().all()

        checks = {
            "has_form": bool(forms),
            "email_verified": False,
            "documents_verified": False,
            "test_documents": False,
        }

        if len(forms) != 1:
            return checks

        form = forms[0]

        if (
            str(form["membership_id"]) != str(mid)
            or str(form["competition_id"]) != str(self.c.id)
            or str(form["user_id"]) != str(uid)
            or form["status"] != "submitted"
        ):
            return checks

        current_email = (
            str(user["email"] or "").strip().casefold()
            if user is not None
            else ""
        )

        submitted_email = str(
            form["email"] or ""
        ).strip().casefold()

        checks["email_verified"] = bool(
            user is not None
            and user["is_active"]
            and user["is_email_verified"]
            and current_email
            and current_email == submitted_email
        )

        def valid_document(prefix):
            content = form[prefix + "_content"]

            if (
                form[prefix + "_id"] is None
                or content is None
                or form[prefix + "_type"] != "text/plain"
                or form[prefix + "_mode"] not in (
                    "approved", "local_test"
                )
            ):
                return False


            if self.config["synthetic"] is not True:
                from app.services.competition_registration_local import (
                    registration_revision_allowed
                )

                revision = {
                    "publication_mode": form[prefix + "_mode"],
                    "document_id": form[prefix + "_document_id"],
                    "approval_document_id": form[prefix + "_approval_id"],
                    "approval_details": form[prefix + "_approval_details"],
                    "content": content,
                }

                if not registration_revision_allowed(
                    revision,
                    synthetic=self.config["synthetic"],
                ):
                    return False

            data = bytes(content)

            digest = sha256(data).hexdigest()

            if (
                digest != form[prefix + "_hash"]
                or digest != form[prefix + "_text_sha256"]
            ):
                return False

            try:
                return bool(data.decode("utf-8").strip())
            except UnicodeError:
                return False

        checks["test_documents"] = (
            form["rules_mode"] == "local_test"
            or form["consent_mode"] == "local_test"
        )

        checks["documents_verified"] = bool(
            form["accepted_at"] is not None
            and form["submitted_at"] is not None
            and valid_document("rules")
            and valid_document("consent")
        )

        return checks

    async def prepare_registration_draft(self, mid, uid):
        await self.require(COMMITTEE)

        if self.slug != "distant-teacher":
            fail(409, "registration.draft_unsupported")

        if not await self.has(PARTICIPANT, uid):
            fail(409, "registration.draft_admission_required")

        review = await self.registration_review_checks(mid, uid)

        if not (
            review["has_form"]
            and review["email_verified"]
            and review["documents_verified"]
        ):
            fail(409, "membership.registration_checks_failed")

        source = await load_submitted_registration(
            self.s,
            competition_id=self.c.id,
            user_id=uid,
            lock=True,
        )

        if (
            source is None
            or str(source["membership_id"]) != str(mid)
            or source["membership_state"] != "approved"
        ):
            fail(409, "registration.source_invalid")

        existing = (
            await self.s.execute(
                select(CompetitionApplication)
                .where(
                    CompetitionApplication.competition_id == self.c.id,
                    CompetitionApplication.user_id == uid,
                )
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()

        # Never overwrite existing applications.
        if existing is not None:
            return existing

        application = CompetitionApplication(
            id=str(uuid4()),
            competition_id=self.c.id,
            user_id=uid,
            status="draft",
            version=1,
            position=source["position"],
            organization_name=source["organization_name"],
            municipality=source["municipality"],
        )

        self.s.add(application)
        await self.s.flush()

        event = CompetitionApplicationEvent(
            id=str(uuid4()),
            application_id=application.id,
            actor_user_id=self.actor_id,
            event_type="draft_created",
            previous_status=None,
            new_status="draft",
        )

        self.s.add(event)
        await self.s.flush()

        return application


    async def decide_membership(self,mid,payload,key):
        await self.require(COMMITTEE);old=await self.replay(key,'membership_decision',{'id':mid,**payload})
        if old is not None:return old
        found=await rows(self.s,'SELECT * FROM competition_memberships WHERE id=:id AND competition_id=:cid FOR UPDATE',id=mid,cid=self.c.id)
        if not found:fail(404,'membership.not_found')
        member=found[0]
        if member['user_id']==self.actor_id:fail(403,'membership.self_decision_forbidden')
        if member['version']!=payload['expected_version']:fail(409,'membership.version_conflict')
        state=payload['state'];previous=member['state']
        if (previous,state) not in {('pending','approved'),('pending','rejected'),('approved','revoked')}:
            fail(409,'membership.transition_forbidden_no_reopen')
        reason=payload.get('reason','').strip()
        if state in ('rejected','revoked') and not reason:fail(422,'membership.reason_required')
        # Competition lock serializes all contest writers; target user lock fences account changes.
        target=(await self.s.execute(select(User).where(User.id==member['user_id']).with_for_update())).scalar_one()
        if state=='approved' and (not target.is_active or not target.is_email_verified):fail(409,'membership.target_inactive')
        if (
            state == "approved"
            and self.slug == "distant-teacher"
            and member["role_code"] in (PARTICIPANT, EXPERT)
        ):
            review = await self.registration_review_checks(
                mid, member["user_id"]
            )

            # Preserve pre-existing memberships without a form.
            # A linked but incomplete or invalid form must fail closed.
            if (
                member["role_code"] == EXPERT
                or self.config["synthetic"] is False
                or review["has_form"]
            ) and not (
                review["has_form"]
                and
                review["email_verified"]
                and review["documents_verified"]
            ):
                fail(409, "membership.registration_checks_failed")

        field={'approved':'verified','rejected':'rejected','revoked':'revoked'}[state]
        await self.s.execute(text(f'UPDATE competition_memberships SET state=:state,{field}_by_user_id=:actor,{field}_at=clock_timestamp(),version=version+1,updated_at=clock_timestamp() WHERE id=:id'),dict(state=state,actor=self.actor_id,id=mid))
        if state=='approved':
            if not await rows(self.s,'SELECT id FROM roles WHERE code=:role',role=member['role_code']):fail(409,'membership.global_role_not_configured')
            await self.s.execute(text('''INSERT INTO user_roles(id,user_id,role_id,organization_id,created_at,updated_at)
SELECT :id,:uid,r.id,NULL,clock_timestamp(),clock_timestamp() FROM roles r WHERE r.code=:role
ON CONFLICT (user_id,role_id) WHERE organization_id IS NULL DO NOTHING'''),dict(id=str(uuid4()),uid=member['user_id'],role=member['role_code']))
        await self.member_event(mid,member['user_id'],state,previous,state,member['version']+1,reason)

        if (
            state == "approved"
            and self.slug == "distant-teacher"
            and member["role_code"] == PARTICIPANT
            and review["has_form"]
        ):
            await self.prepare_registration_draft(
                mid, member["user_id"]
            )

        response={'id':mid,'state':state,'version':member['version']+1}
        return await self.event(key,'membership_decision',{'id':mid,**payload},response,subject=mid,before={'state':previous},after=response)

    async def member_history(self,mid):
        member=await rows(self.s,'SELECT user_id FROM competition_memberships WHERE id=:id AND competition_id=:cid',id=mid,cid=self.c.id)
        if not member or (member[0]['user_id']!=self.actor_id and not await self.has(COMMITTEE)):fail(404,'membership.not_found')
        return await rows(self.s,'SELECT event_type,previous_state,new_state,membership_version,occurred_at,reason FROM competition_membership_events WHERE membership_id=:id AND competition_id=:cid ORDER BY membership_version',id=mid,cid=self.c.id)

    async def own_application(self):
        await self.require(PARTICIPANT)
        query=select(CompetitionApplication).where(CompetitionApplication.competition_id==self.c.id,CompetitionApplication.user_id==self.actor_id).execution_options(populate_existing=True)
        if not self._read_only:
            query=query.with_for_update()
        return (await self.s.execute(query)).scalar_one_or_none()

    @staticmethod
    def app_view(app):
        return jsonable({k:getattr(app,k) for k in ('id','competition_id','status','version','position','organization_name','municipality','submitted_at')}) if app else None

    async def draft(self,payload,key):
        await self.require(PARTICIPANT)
        if self.slug!='distant-teacher':fail(409,'draft.only_distant_teacher_supported')
        await self.registration()
        return await save_draft(self.s,actor_id=self.actor_id,changes={k:v for k,v in payload.items() if k!='expected_version'},expected_version=payload.get('expected_version'),idempotency_key=key)

    async def revision(self):
        query=select(CompetitionConsentRevision).where(CompetitionConsentRevision.id==self.c.active_consent_revision_id)
        if not self._read_only:
            query=query.with_for_update()
        revision=(await self.s.execute(query)).scalar_one_or_none()
        now=(await self.s.execute(select(func.clock_timestamp()))).scalar_one()
        if self.config['synthetic'] is True:
            approved = bool(
                revision
                and revision.document_id == 'local-demo-only'
            )
        else:
            from app.services.competition_registration_local import (
                registration_revision_allowed
            )

            approved = bool(
                revision is not None
                and registration_revision_allowed(
                    {
                        'publication_mode': revision.publication_mode,
                        'document_id': revision.document_id,
                        'approval_document_id': revision.approval_document_id,
                        'approval_details': revision.approval_details,
                        'content': revision.content,
                    },
                    synthetic=self.config['synthetic'],
                )
            )

        validate_presentable_revision(
            self.c,
            revision,
            now=now,
            approved=approved,
        )
        return revision,now

    async def consent_view(self):
        await self.require(PARTICIPANT);r,_=await self.revision()
        accepted=await rows(self.s,'''SELECT 1 FROM competition_application_consents a JOIN competition_applications p ON p.id=a.application_id
WHERE p.competition_id=:cid AND p.user_id=:uid AND a.revision_id=:rid AND a.actor_user_id=:uid AND a.consent_text_sha256=:sha''',cid=self.c.id,uid=self.actor_id,rid=r.id,sha=r.content_sha256)
        return {'revision_id':r.id,'version':r.version,'content':r.content.decode(),'sha256':r.content_sha256,'synthetic':self.config['synthetic'],'accepted':bool(accepted)}

    async def accept_consent(self,payload,key):
        app=await self.own_application()
        if not app:fail(404,'application.not_found')
        old=await self.replay(key,'consent',payload)
        if old is not None:return old
        await self.registration()
        if app.status!='draft' or payload['accepted'] is not True:fail(409,'consent.explicit_draft_confirmation_required')
        r,now=await self.revision()
        if r.id!=payload['revision_id']:fail(409,'consent.revision_changed')
        old=(await self.s.execute(select(CompetitionApplicationConsent).where(CompetitionApplicationConsent.application_id==app.id,CompetitionApplicationConsent.revision_id==r.id))).scalar_one_or_none()
        if old:
            validate_existing_acceptance(old,app,r,self.user,now=now)
            event=(await self.s.execute(select(CompetitionApplicationEvent).where(CompetitionApplicationEvent.consent_id==old.id,CompetitionApplicationEvent.event_type=='consent_accepted'))).scalar_one_or_none()
            validate_acceptance_audit(event,old);consent=old
        else:
            consent=CompetitionApplicationConsent(application_id=app.id,competition_id=self.c.id,actor_user_id=self.actor_id,revision_id=r.id,consent_version=r.version,consent_text_sha256=r.content_sha256,acceptance_method=ACCEPTANCE_METHOD,consented_at=now)
            self.s.add(consent);await self.s.flush()
            self.s.add(CompetitionApplicationEvent(application_id=app.id,actor_user_id=self.actor_id,revision_id=r.id,consent_id=consent.id,event_type='consent_accepted',created_at=now,previous_status='draft',new_status='draft'));await self.s.flush()
        return await self.event(key,'consent',payload,{'consent_id':consent.id,'revision_id':r.id,'accepted':True},subject=app.id)

    async def install_test_consent(self,key):
        await self.require(COMMITTEE)
        if self.config['synthetic'] is not True:
            fail(409, 'competition.test_consent_forbidden')
        old=await self.replay(key,'install_test_consent',{})
        if old is not None:return old
        if self.c.status!='draft':fail(409,'consent.configuration_frozen')
        now=(await self.s.execute(select(func.clock_timestamp()))).scalar_one()
        r=CompetitionConsentRevision(competition_id=self.c.id,document_id='local-demo-only',
            version='demo-'+str(uuid4()),content_type='text/plain',content=DEMO_CONSENT.encode(),
            content_sha256=hashlib.sha256(DEMO_CONSENT.encode()).hexdigest(),effective_at=now,
            approval_document_id='LOCAL-DEMO-NOT-LEGAL',approval_details='Synthetic local demonstration only',
            registered_by_user_id=self.actor_id,registered_at=now)
        self.s.add(r);await self.s.flush();self.c.active_consent_revision_id=r.id;await self.s.flush()
        await self.s.execute(text('UPDATE competition_workspace_settings SET version=version+1,updated_at=clock_timestamp() WHERE competition_id=:cid'),{'cid':self.c.id})
        self.config['version']+=1
        return await self.event(key,'install_test_consent',{},self.view_config(),subject=r.id)

    async def material_list(self,app=None):
        app=app or await self.own_application()
        if not app:return []
        return await rows(self.s,'''SELECT m.id,m.slot_key,m.version,m.current_version_id,v.version_number,v.original_filename,v.size_bytes,v.sha256,v.detected_content_type
FROM competition_materials m JOIN competition_material_versions v ON v.id=m.current_version_id
WHERE m.application_id=:aid AND m.competition_id=:cid ORDER BY m.slot_key''',aid=app.id,cid=self.c.id)

    def material_path(self,key,app_id):
        if not re.fullmatch(r'competition-demo-v1/[0-9a-f-]{36}/[0-9a-f-]{36}/[0-9a-f-]{36}\.txt',key):
            fail(409,'material.storage_identity_invalid')
        if not key.startswith('competition-demo-v1/'+self.c.id+'/'+app_id+'/'):
            fail(409,'material.storage_scope_invalid')
        root=Path(settings.document_storage_dir).resolve()
        path=(root/key).resolve()
        if not path.is_relative_to(root) or path.is_symlink():fail(409,'material.storage_scope_invalid')
        return path

    async def upload(self,filename,slot,expected,body,key):
        if self.config['synthetic'] is not True:fail(409,'competition.demo_upload_forbidden')
        app=await self.own_application()
        if not app:fail(404,'application.not_found')
        payload={'filename':filename,'slot':slot,'expected_version':expected,'sha256':hashlib.sha256(body).hexdigest()}
        old=await self.replay(key,'material_upload',payload)
        if old is not None:return old
        await self.registration()
        if app.status!='draft' or app.version!=expected:fail(409,'application.version_or_state_conflict')
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}',slot):fail(422,'material.invalid_slot')
        validate_upload_request({'original_filename':filename,'material_type':'demonstration','declared_content_type':'text/plain','declared_size':len(body)},POLICY)
        if not body or len(body)>POLICY.max_file_bytes or detect_content(body)!='text/plain':fail(415,'material.only_test_utf8_text_allowed')
        content=body.decode('utf-8',errors='strict')
        if any(ord(c)<32 and c not in '\r\n\t' for c in content):fail(415,'material.control_characters_forbidden')
        materials=await self.material_list(app)
        previous=(await self.s.execute(select(CompetitionMaterial).where(CompetitionMaterial.application_id==app.id,CompetitionMaterial.slot_key==slot).with_for_update())).scalar_one_or_none()
        if not previous and len(materials)>=POLICY.max_files:fail(413,'material.file_count_exceeded')
        if sum(m['size_bytes'] for m in materials)+len(body)>POLICY.max_total_bytes:fail(413,'material.total_quota_exceeded')
        mid=previous.id if previous else str(uuid4())
        if previous is None:
            previous=CompetitionMaterial(id=mid,application_id=app.id,competition_id=self.c.id,slot_key=slot,material_type='demonstration',version=1)
            self.s.add(previous);await self.s.flush()
        old_version=(await self.s.get(CompetitionMaterialVersion,previous.current_version_id)) if previous.current_version_id else None
        number=old_version.version_number+1 if old_version else 1
        operation=str(uuid5(NAMESPACE_URL,self.c.id+':'+app.id+':'+key))
        v=CompetitionMaterialVersion(material_id=mid,application_id=app.id,competition_id=self.c.id,
            version_number=number,previous_version_id=old_version.id if old_version else None,
            previous_version_number=old_version.version_number if old_version else None,operation_id=operation,
            technical_status='reserved',original_filename=filename,declared_content_type='text/plain',uploaded_by_user_id=self.actor_id)
        self.s.add(v);await self.s.flush()
        for state in ('receiving','quarantined'):
            assert_material_transition(v.technical_status,state,policy_approved=True);v.technical_status=state;await self.s.flush()
        storage_key=f'competition-demo-v1/{self.c.id}/{app.id}/{operation}.txt'
        path=self.material_path(storage_key,app.id);path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
        try:
            with path.open('xb') as f:f.write(body);f.flush();__import__('os').fsync(f.fileno())
        except FileExistsError:
            if hashlib.sha256(path.read_bytes()).hexdigest()!=payload['sha256']:fail(409,'material.storage_collision')
        assert_material_transition(v.technical_status,'ready',policy_approved=True,validation_passed=True)
        v.technical_status='ready';v.storage_backend='private-local';v.storage_key=storage_key;v.size_bytes=len(body)
        v.sha256=payload['sha256'];v.detected_content_type='text/plain';v.ready_at=(await self.s.execute(select(func.clock_timestamp()))).scalar_one()
        v.validation_result={'decision':'passed','policy':'local-demo-utf8-text-v1','utf8_text_only':True}
        await self.s.flush()
        previous.current_version_id=v.id;previous.version+=1;app.version+=1
        self.s.add(CompetitionApplicationEvent(application_id=app.id,actor_user_id=self.actor_id,event_type='material_ready',material_version_id=v.id,previous_status='draft',new_status='draft'))
        await self.s.flush()
        return await self.event(key,'material_upload',payload,{'material_id':mid,'version_id':v.id,'version':number,'application_version':app.version},subject=v.id)

    async def download(self,version_id):
        v=(await self.s.execute(select(CompetitionMaterialVersion).where(CompetitionMaterialVersion.id==version_id,CompetitionMaterialVersion.competition_id==self.c.id))).scalar_one_or_none()
        if not v or v.technical_status!='ready':fail(404,'material.not_found')
        app=await self.s.get(CompetitionApplication,v.application_id)
        if not app or app.competition_id!=self.c.id:fail(404,'material.not_found')
        await self.require_material_version(v)
        path=self.material_path(v.storage_key,app.id)
        if not path.is_file():fail(503,'material.content_unavailable')
        body=path.read_bytes()
        if len(body)!=v.size_bytes or hashlib.sha256(body).hexdigest()!=v.sha256:fail(503,'material.integrity_failed')
        return body,v.original_filename

    async def material_versions(self,mid):
        material=await self.s.get(CompetitionMaterial,mid)
        if not material or material.competition_id!=self.c.id:fail(404,'material.not_found')
        app=await self.s.get(CompetitionApplication,material.application_id)
        if not app or app.competition_id!=self.c.id:fail(404,'material.not_found')
        own=app.user_id==self.actor_id and await self.has(PARTICIPANT)
        staff=await self.has(COMMITTEE)
        if own or staff:
            return await rows(self.s,'''SELECT v.id,v.version_number,v.original_filename,v.size_bytes,v.sha256,v.technical_status,v.created_at,(v.validation_result->'preview'->>'page_count') AS page_count
FROM competition_material_versions v WHERE v.material_id=:mid AND v.application_id=:aid AND v.competition_id=:cid ORDER BY version_number''',mid=mid,aid=app.id,cid=self.c.id)
        if not await self.expert_assigned(app):fail(404,'material.not_found')
        sealed,visible=await self.expert_submitted_materials(app)
        matches=[dict(id=v['version_id'], version_number=v['version_number'],
            original_filename=v['original_filename'], size_bytes=v['size_bytes'],
            sha256=v['sha256'],technical_status='ready',created_at=v['created_at'],
            page_count=v['page_count']) for v in visible if v['id']==mid]
        if not sealed or not matches:fail(404,'material.not_found')
        return matches

    async def require_material_version(self,version):
        if version.competition_id!=self.c.id or version.technical_status!='ready':
            fail(404,'material.not_found')
        allowed=await self.material_versions(version.material_id)
        if not any(row['id']==version.id for row in allowed):
            fail(404,'material.not_found')

    async def submit(self,expected,key):
        if self.config['synthetic'] is not True:fail(409,'competition.demo_submission_forbidden')
        app=await self.own_application()
        if not app:fail(404,'application.not_found')
        payload={'expected_version':expected};old=await self.replay(key,'submission',payload)
        if old is not None:return old
        await self.registration()
        if app.version!=expected:fail(409,'submission.version_conflict')

        registration_source = await load_submitted_registration(
            self.s,
            competition_id=self.c.id,
            user_id=self.actor_id,
            lock=True,
        )

        submission_full_name = self.user.full_name
        submission_email = self.user.email

        if registration_source is not None:
            if registration_source["membership_state"] != "approved":
                fail(403, "registration.admission_required")

            for field in (
                "position",
                "organization_name",
                "municipality",
            ):
                if getattr(app, field) != registration_source[field]:
                    fail(409, "submission.registration_data_conflict")

            current_email = str(
                self.user.email or ""
            ).strip().casefold()

            registered_email = registration_source[
                "email"
            ].strip().casefold()

            if current_email != registered_email:
                fail(409, "submission.registration_email_conflict")

            submission_full_name = registration_source["full_name"]
            submission_email = registration_source["email"]

        r,now=await self.revision()
        consent=(await self.s.execute(select(CompetitionApplicationConsent).where(CompetitionApplicationConsent.application_id==app.id,CompetitionApplicationConsent.revision_id==r.id))).scalar_one_or_none()
        if consent is None:fail(409,'submission.consent_required')
        validate_existing_acceptance(consent,app,r,self.user,now=now)
        audit=(await self.s.execute(select(CompetitionApplicationEvent).where(CompetitionApplicationEvent.consent_id==consent.id,CompetitionApplicationEvent.event_type=='consent_accepted'))).scalar_one_or_none()
        validate_acceptance_audit(audit,consent)
        fields=assert_can_submit(status=app.status,full_name=submission_full_name,email=submission_email,
            account_active=self.user.is_active,email_verified=self.user.is_email_verified,position=app.position,
            organization_name=app.organization_name,municipality=app.municipality,consent_verified=True,registration_open=True)
        materials=await self.material_list(app)
        if not materials:fail(409,'submission.material_required')
        versions=[]
        for material in materials:
            v=await self.s.get(CompetitionMaterialVersion,material['current_version_id'])
            if (v.validation_result or {}).get('policy')=='distant-teacher-package-v1':
                if v.id not in getattr(self,'_package_verified',set()):fail(409,'submission.package_verification_required')
            else:
                path=self.material_path(v.storage_key,app.id)
                if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest()!=v.sha256:fail(409,'submission.material_integrity')
            versions.append(v)
        await self.registration()
        app.full_name_snapshot=fields['full_name_snapshot'];app.email_snapshot=fields['email_snapshot']
        app.status='submitted';app.version+=1;app.submitted_at=now
        event=CompetitionApplicationEvent(application_id=app.id,actor_user_id=self.actor_id,event_type='application_submitted',
            previous_status='draft',new_status='submitted',revision_id=r.id,consent_id=consent.id,material_snapshot_state='building')
        self.s.add(event);await self.s.flush();validate_snapshot_links(event,versions)
        for v in versions:self.s.add(CompetitionSubmissionMaterial(submission_event_id=event.id,material_version_id=v.id,application_id=app.id,material_id=v.material_id))
        await self.s.flush();event.material_snapshot_state='sealed';event.material_snapshot_sealed_at=(await self.s.execute(select(func.clock_timestamp()))).scalar_one();await self.s.flush()
        response=self.app_view(app)
        if hasattr(self,'_package_snapshot'):response['package_snapshot']=self._package_snapshot
        return await self.event(key,'submission',payload,response,subject=app.id)

    async def applications(self,query='',status=None):
        await self.require(COMMITTEE)
        return jsonable(await rows(self.s,'''SELECT a.id,a.user_id,a.status,a.version,a.position,a.organization_name,a.municipality,COALESCE(NULLIF(btrim(a.full_name_snapshot),''),reg.full_name,NULLIF(btrim(u.full_name),''),'Участник') AS full_name,u.email,a.submitted_at,
 COALESCE((SELECT jsonb_agg(jsonb_build_object('expert_user_id',j.expert_user_id,'full_name',COALESCE(NULLIF(e.full_name,''),'Эксперт'),'finalized',j.finalized,
 'in_progress',NOT j.finalized AND (j.version>1 OR COALESCE(j.scores,'{}'::jsonb)<>'{}'::jsonb OR NULLIF(btrim(j.comment),'') IS NOT NULL),
 'assessment',CASE WHEN j.finalized THEN jsonb_build_object('criteria',j.criteria,'scores',j.scores,'comment',COALESCE(j.comment,'')) ELSE NULL END) ORDER BY e.full_name,j.expert_user_id)
 FROM competition_jury_assignments j JOIN users e ON e.id=j.expert_user_id
 WHERE j.competition_id=a.competition_id AND j.application_id=a.id),'[]'::jsonb) AS assigned_experts
FROM competition_applications a JOIN users u ON u.id=a.user_id
LEFT JOIN LATERAL (
 SELECT CASE WHEN count(*)=1 AND bool_and(m.role_code='competition_participant'
  AND r.submitted_at IS NOT NULL AND r.accepted_at IS NOT NULL
  AND NULLIF(btrim(r.last_name),'') IS NOT NULL AND NULLIF(btrim(r.first_name),'') IS NOT NULL)
 THEN max(concat_ws(' ',NULLIF(btrim(r.last_name),''),NULLIF(btrim(r.first_name),''),NULLIF(btrim(r.middle_name),''))) END AS full_name
 FROM competition_registration_intents r
 LEFT JOIN competition_memberships m ON m.id=r.membership_id AND m.competition_id=r.competition_id AND m.user_id=r.user_id
 WHERE a.status='draft' AND r.competition_id=a.competition_id AND r.user_id=a.user_id AND r.status='submitted'
) reg ON true
WHERE a.competition_id=:cid
AND (CAST(:status AS text) IS NULL OR a.status=:status) AND (COALESCE(NULLIF(btrim(a.full_name_snapshot),''),reg.full_name,NULLIF(btrim(u.full_name),''),'Участник') ILIKE :q OR u.full_name ILIKE :q OR u.email ILIKE :q OR a.organization_name ILIKE :q)
ORDER BY CASE WHEN a.status IN ('submitted','under_review') THEN 0 WHEN a.status='admitted' THEN 1 WHEN a.status='rejected' THEN 2 ELSE 3 END,a.created_at,a.id LIMIT 200''',cid=self.c.id,status=status,q='%'+query+'%'))

    async def expert_assigned(self, app):
        if not app or app.competition_id != self.c.id or app.status != 'admitted':
            return False
        return await self.has(EXPERT) and bool(await rows(
            self.s, """SELECT id FROM competition_jury_assignments
WHERE competition_id=:cid AND application_id=:aid AND expert_user_id=:uid
AND applicant_user_id=:owner""", cid=self.c.id, aid=app.id,
            uid=self.actor_id, owner=app.user_id))

    async def expert_submitted_materials(self, app):
        # The caller has already checked the assignment. Never follow current_version_id.
        from app.services import competition_package_policy as policy
        from app.services.competition_package_finalization import expert_slot_visible, logical_slot
        sealed = await rows(self.s, """SELECT id FROM competition_application_events
WHERE application_id=:aid AND actor_user_id=:owner
AND event_type='application_submitted' AND material_snapshot_state='sealed'
AND material_snapshot_sealed_at IS NOT NULL""", aid=app.id, owner=app.user_id)
        if len(sealed) != 1:
            return False, []
        versions = await rows(self.s, """SELECT m.id,m.slot_key,m.material_type,
v.id AS version_id,v.version_number,v.original_filename,v.size_bytes,v.sha256,
v.detected_content_type,v.created_at,v.validation_result
FROM competition_submission_materials sm
JOIN competition_materials m ON m.id=sm.material_id
AND m.application_id=sm.application_id
JOIN competition_material_versions v ON v.id=sm.material_version_id
AND v.material_id=m.id AND v.application_id=sm.application_id
AND v.competition_id=m.competition_id
WHERE sm.submission_event_id=:event AND sm.application_id=:aid
AND sm.submission_event_type='application_submitted' AND sm.version_status='ready'
AND m.competition_id=:cid AND v.technical_status='ready'
ORDER BY m.slot_key,m.id""", event=sealed[0]['id'], aid=app.id, cid=self.c.id)
        visible = []
        for v in versions:
            validation = v.get('validation_result')
            if not isinstance(validation, dict):
                continue
            if (v['material_type'] == policy.MATERIAL_TYPE
                    and validation.get('policy') == policy.POLICY_ID
                    and expert_slot_visible(v['slot_key'], v['material_type'])):
                slot = logical_slot(v['slot_key'])
                preview = validation.get('preview')
                page_count = preview.get('page_count') if isinstance(preview, dict) else None
                if type(page_count) is not int or page_count < 1:
                    page_count = None
                legacy = False
            elif (self.config.get('synthetic') is True
                    and v['material_type'] == 'demonstration'
                    and validation.get('policy') == 'local-demo-utf8-text-v1'
                    and v['detected_content_type'] == 'text/plain'):
                # Preserve the earlier local-only synthetic text fixture; no real package slots.
                slot, page_count, legacy = 'demonstration', None, True
            else:
                continue
            visible.append(dict(id=v['id'], slot=slot, version_id=v['version_id'],
                version_number=v['version_number'], original_filename=v['original_filename'],
                size_bytes=v['size_bytes'], sha256=v['sha256'],
                detected_content_type=v['detected_content_type'], created_at=v['created_at'],
                page_count=page_count, legacy=legacy))
        return True, visible

    async def expert_submitted_links(self, app):
        # Only the sealed submission receipt, never the participant's current editable profile.
        records = await rows(self.s, """SELECT response FROM competition_workflow_events
WHERE competition_id=:cid AND actor_user_id=:owner AND subject_id=:aid
AND kind='submission' LIMIT 2""", cid=self.c.id, owner=app.user_id, aid=app.id)
        if len(records) != 1:
            return {}
        response = records[0]['response']
        if not isinstance(response, dict) or response.get('id') != app.id:
            return {}
        snapshot = response.get('package_snapshot')
        details = snapshot.get('details') if isinstance(snapshot, dict) else None
        value = details.get('value') if isinstance(details, dict) else None
        if not isinstance(value, dict):
            return {}
        links = value.get('links')
        if not isinstance(links, dict):
            links = {}
        # Exclude profile sections and contact data. The contest material itself may
        # contain author information; this is not a claim of anonymous review.
        def safe_url(raw):
            if (not isinstance(raw, str) or not raw or len(raw)>2000 or '\\' in raw
                    or any(ch.isspace() or ord(ch)<32 or ord(ch)==127 for ch in raw)):
                return None
            try:
                url = urlsplit(raw)
                if url.scheme in ('http','https') and url.hostname and not url.username and not url.password:
                    return raw
            except ValueError:
                pass
            return None
        result = {}
        for key in ('video_organization_url', 'video_vk_url'):
            link = safe_url(links.get(key))
            if link:
                result[key] = link
        exercise = safe_url(value.get('exercise_url'))
        if exercise:
            result['exercise_url'] = exercise
        return result

    async def committee_package_detail(self, app):
        await self.require(COMMITTEE)
        from app.services import competition_package_policy as policy
        sealed = False
        profile, links = None, {}
        if app.status == 'draft':
            source = await rows(self.s, """SELECT m.id,m.slot_key,m.material_type,m.version,
v.id AS version_id,v.version_number,v.original_filename,v.size_bytes,v.sha256,
v.detected_content_type,v.created_at,v.validation_result
FROM competition_materials m JOIN competition_material_versions v ON v.id=m.current_version_id
AND v.material_id=m.id AND v.application_id=m.application_id AND v.competition_id=m.competition_id
WHERE m.application_id=:aid AND m.competition_id=:cid AND v.technical_status='ready'
ORDER BY m.slot_key,m.id""",aid=app.id,cid=self.c.id)
        else:
            events = await rows(self.s, """SELECT id FROM competition_application_events
WHERE application_id=:aid AND actor_user_id=:owner
AND event_type='application_submitted' AND material_snapshot_state='sealed'
AND material_snapshot_sealed_at IS NOT NULL""",aid=app.id,owner=app.user_id)
            source = []
            if len(events)==1:
                sealed = True
                source = await rows(self.s, """SELECT m.id,m.slot_key,m.material_type,m.version,
v.id AS version_id,v.version_number,v.original_filename,v.size_bytes,v.sha256,
v.detected_content_type,v.created_at,v.validation_result
FROM competition_submission_materials sm
JOIN competition_materials m ON m.id=sm.material_id AND m.application_id=sm.application_id
JOIN competition_material_versions v ON v.id=sm.material_version_id
AND v.material_id=m.id AND v.application_id=sm.application_id AND v.competition_id=m.competition_id
WHERE sm.submission_event_id=:event AND sm.application_id=:aid
AND sm.submission_event_type='application_submitted' AND sm.version_status='ready'
AND m.competition_id=:cid AND v.technical_status='ready' ORDER BY m.slot_key,m.id""",
                    event=events[0]['id'],aid=app.id,cid=self.c.id)
                receipts = await rows(self.s, """SELECT response FROM competition_workflow_events
WHERE competition_id=:cid AND actor_user_id=:owner AND subject_id=:aid
AND kind='submission' LIMIT 2""",cid=self.c.id,owner=app.user_id,aid=app.id)
                receipt = receipts[0]['response'] if len(receipts)==1 else None
                snapshot = receipt.get('package_snapshot') if isinstance(receipt,dict) and receipt.get('id')==app.id else None
                saved = snapshot.get('materials') if isinstance(snapshot,dict) else None
                if (isinstance(saved,list) and all(isinstance(item,dict) and isinstance(item.get('version_id'),str) for item in saved)
                    and len(saved)==len(source) and {item['version_id'] for item in saved}=={v['version_id'] for v in source}):
                    details = snapshot.get('details')
                    value = details.get('value') if isinstance(details,dict) else None
                    sections = value.get('sections') if isinstance(value,dict) else None
                    if isinstance(sections,dict):
                        profile = {k:v for k,v in sections.items() if k in ('general','employment','education','social_activity','publication','contacts')
                            and isinstance(v,str) and len(v)<=4000 and v.strip()}
                    links = await self.expert_submitted_links(app)
        materials = []
        for v in source:
            validation = v.get('validation_result')
            package = v['material_type']==policy.MATERIAL_TYPE and isinstance(validation,dict) and validation.get('policy')==policy.POLICY_ID
            slot = v['slot_key'].removeprefix('package_v1_') if package and v['slot_key'].startswith('package_v1_') else 'demonstration'
            preview = validation.get('preview') if package else None
            count = preview.get('page_count') if isinstance(preview,dict) else None
            if type(count) is not int or count<1 or (isinstance(preview,dict) and preview.get('version_id')!=v['version_id']):
                count = None
            materials.append({**{k:v[k] for k in ('id','slot_key','version','version_id','version_number','original_filename','size_bytes','sha256','detected_content_type','created_at')},
                'version':v['version_number'] if sealed else v['version'],'slot':slot,'current_version_id':v['version_id'],'page_count':count,'legacy':not package})
        name_rows = await rows(self.s, """SELECT COALESCE(NULLIF(btrim(a.full_name_snapshot),''),reg.full_name,NULLIF(btrim(u.full_name),''),'Участник') AS full_name
FROM competition_applications a JOIN users u ON u.id=a.user_id
LEFT JOIN LATERAL (
 SELECT CASE WHEN count(*)=1 AND bool_and(m.role_code='competition_participant'
  AND r.submitted_at IS NOT NULL AND r.accepted_at IS NOT NULL
  AND NULLIF(btrim(r.last_name),'') IS NOT NULL AND NULLIF(btrim(r.first_name),'') IS NOT NULL)
 THEN max(concat_ws(' ',NULLIF(btrim(r.last_name),''),NULLIF(btrim(r.first_name),''),NULLIF(btrim(r.middle_name),''))) END AS full_name
 FROM competition_registration_intents r
 LEFT JOIN competition_memberships m ON m.id=r.membership_id AND m.competition_id=r.competition_id AND m.user_id=r.user_id
 WHERE a.status='draft' AND r.competition_id=a.competition_id AND r.user_id=a.user_id AND r.status='submitted'
) reg ON true
WHERE a.id=:aid AND a.competition_id=:cid""",aid=app.id,cid=self.c.id)
        name = name_rows[0]['full_name'] if len(name_rows)==1 else None
        return jsonable({'application':{**self.app_view(app),'full_name':name},'materials':materials,
            'sealed':sealed,'profile':profile,'links':links})

    async def application_detail(self,aid,*,expert_view=False):
        app=(await self.s.execute(select(CompetitionApplication).where(CompetitionApplication.id==aid,CompetitionApplication.competition_id==self.c.id))).scalar_one_or_none()
        if not app:fail(404,'application.not_found')
        if not expert_view and await self.has(COMMITTEE):
            return await self.committee_package_detail(app)
        if not await self.expert_assigned(app):fail(404,'application.not_found')
        sealed,materials=await self.expert_submitted_materials(app)
        links=await self.expert_submitted_links(app) if sealed else {}
        return jsonable({'application':{'id':app.id,'status':app.status,'submitted_at':app.submitted_at},
            'materials':materials,'links':links,'sealed':sealed,'expert_view':True})

    async def review_application(self,aid,payload,key):
        await self.require(COMMITTEE);old=await self.replay(key,'application_review',{'id':aid,**payload})
        if old is not None:return old
        if self.c.status not in ('registration','review'):fail(409,'competition.review_stage_required')
        app=(await self.s.execute(select(CompetitionApplication).where(CompetitionApplication.id==aid,CompetitionApplication.competition_id==self.c.id).with_for_update())).scalar_one_or_none()
        if not app:fail(404,'application.not_found')
        if app.user_id==self.actor_id:fail(403,'application.self_review_forbidden')
        if app.version!=payload['expected_version'] or app.status not in ('submitted','under_review'):fail(409,'application.review_conflict')
        if payload['status'] not in ('admitted','rejected'):fail(422,'application.invalid_review')
        if payload['status']=='rejected' and not payload.get('reason','').strip():fail(422,'application.reason_required')
        previous=app.status;app.status=payload['status'];app.version+=1
        self.s.add(CompetitionApplicationEvent(application_id=app.id,actor_user_id=self.actor_id,event_type='application_'+app.status,previous_status=previous,new_status=app.status));await self.s.flush()
        return await self.event(key,'application_review',{'id':aid,**payload},self.app_view(app),subject=aid,before={'status':previous},after={'status':app.status,'reason':payload.get('reason')})

    async def assign(self,aid,expert_id,key):
        await self.require(COMMITTEE);payload={'application_id':aid,'expert_id':expert_id};old=await self.replay(key,'jury_assignment',payload)
        if old is not None:return old
        if self.c.status not in ('registration','review') or not await self.has(EXPERT,expert_id):fail(409,'jury.active_expert_and_review_required')
        app=(await self.s.execute(select(CompetitionApplication).where(CompetitionApplication.id==aid,CompetitionApplication.competition_id==self.c.id))).scalar_one_or_none()
        if not app or app.status!='admitted':fail(409,'jury.admitted_application_required')
        if app.user_id==expert_id:fail(403,'jury.self_assessment_forbidden')
        if await rows(self.s,'SELECT id FROM competition_jury_assignments WHERE competition_id=:cid AND application_id=:aid AND expert_user_id=:uid',cid=self.c.id,aid=aid,uid=expert_id):
            fail(409,'jury.assignment_exists')
        jid=str(uuid4())
        await self.s.execute(text('''INSERT INTO competition_jury_assignments(id,competition_id,application_id,applicant_user_id,expert_user_id,assigned_by_user_id,criteria)
VALUES(:id,:cid,:aid,:applicant,:expert,:actor,CAST(:criteria AS jsonb))'''),dict(id=jid,cid=self.c.id,aid=aid,applicant=app.user_id,expert=expert_id,actor=self.actor_id,criteria=json.dumps(self.config['criteria'])))
        return await self.event(key,'jury_assignment',payload,{'id':jid,'version':1},subject=jid)

    async def assignments(self):
        await self.require(EXPERT)
        # Reveal only the participant name of a work this expert may access.
        # Keep every existing assignment and its score snapshot unchanged.
        return await rows(self.s,'''SELECT j.id,j.application_id,j.criteria,j.scores,j.comment,j.version,j.finalized,
 COALESCE(NULLIF(btrim(a.full_name_snapshot),''),NULLIF(btrim(u.full_name),'')) AS participant_full_name
FROM competition_jury_assignments j
LEFT JOIN competition_applications a ON a.id=j.application_id AND a.competition_id=j.competition_id
 AND a.user_id=j.applicant_user_id AND a.status='admitted'
LEFT JOIN users u ON u.id=a.user_id
WHERE j.competition_id=:cid AND j.expert_user_id=:uid ORDER BY j.id''',cid=self.c.id,uid=self.actor_id)

    async def score(self,jid,payload,key):
        await self.require(EXPERT);old=await self.replay(key,'jury_score',{'id':jid,**payload})
        if old is not None:return old
        if self.c.status not in ('registration','review'):fail(409,'jury.review_stage_required')
        found=await rows(self.s,'SELECT * FROM competition_jury_assignments WHERE id=:id AND competition_id=:cid AND expert_user_id=:uid FOR UPDATE',id=jid,cid=self.c.id,uid=self.actor_id)
        if not found:fail(404,'jury.assignment_not_found')
        j=found[0]
        if not self.config['synthetic']:
            operational_score_maximum(self.config['criteria'], 'jury.operational_criteria_mismatch')
            if j['criteria'] != self.config['criteria']:
                fail(409, 'jury.operational_criteria_mismatch')
        if j['finalized'] or j['version']!=payload['expected_version']:fail(409,'jury.version_or_finalized_conflict')
        scores=payload['scores'];criteria={c['code']:c['max'] for c in j['criteria']}
        if not set(scores).issubset(criteria) or any(type(v) is not int or not 0<=v<=criteria[k] for k,v in scores.items()):fail(422,'jury.score_range')
        if payload['finalized'] and (not criteria or set(scores)!=set(criteria)):fail(422,'jury.score_range')
        await self.s.execute(text('UPDATE competition_jury_assignments SET scores=CAST(:scores AS jsonb),comment=:comment,finalized=:finalized,version=version+1,updated_at=clock_timestamp() WHERE id=:id'),dict(scores=json.dumps(scores),comment=payload.get('comment',''),finalized=payload['finalized'],id=jid))
        response={'id':jid,'scores':scores,'finalized':payload['finalized'],'version':j['version']+1}
        return await self.event(key,'jury_score',{'id':jid,**payload},response,subject=jid,after=response)

    @staticmethod
    def _result_assessment_totals(assignments, expected_criteria=None):
        """Use sealed criteria snapshots; never interpret an absent score as zero."""
        totals=[];maximums=[]
        for j in assignments:
            if j['finalized'] is not True:
                return None
            criteria=j['criteria'];scores=j['scores']
            if expected_criteria is not None and criteria!=expected_criteria:return None
            if not isinstance(criteria,list) or not criteria or not isinstance(scores,dict):
                return None
            limits={}
            for c in criteria:
                if (not isinstance(c,dict) or not isinstance(c.get('code'),str) or not c['code']
                        or c['code'] in limits or type(c.get('max')) is not int or c['max']<0):
                    return None
                limits[c['code']]=c['max']
            if set(scores)!=set(limits) or any(type(v) is not int or not 0<=v<=limits[k] for k,v in scores.items()):
                return None
            totals.append(Decimal(sum(scores.values())));maximums.append(sum(limits.values()))
        if not totals:return None
        # Same approved arithmetic for both distinct profiles; no scale conversion.
        score=(sum(totals)/len(totals)).quantize(Decimal('.01'),rounding=ROUND_HALF_UP)
        return str(score),maximums[0] if all(m==maximums[0] for m in maximums) else None

    @staticmethod
    def _rank_result_rows(scores):
        scores.sort(key=lambda x:(-Decimal(x['score']),x['application_id']))
        previous=None;rank=0
        for row in scores:
            if row['score']!=previous:rank+=1
            previous=row['score'];row['rank']=rank
        return scores

    async def committee_results_progress(self):
        await self.require(COMMITTEE)
        synthetic=self.config['synthetic']
        method=result_method(synthetic)
        expected_criteria = None if synthetic else self.config['criteria']
        maximum = None if synthetic else operational_score_maximum(expected_criteria)
        # The existing publication gate treats submitted/under_review as pending.
        status_rows=await rows(self.s,"SELECT status,count(*) AS count FROM competition_applications WHERE competition_id=:cid GROUP BY status",cid=self.c.id)
        statuses={r['status']:r['count'] for r in status_rows}
        apps=await rows(self.s,"""SELECT a.id,COALESCE(NULLIF(btrim(a.full_name_snapshot),''),NULLIF(btrim(u.full_name),''),'Участник') AS full_name,a.organization_name FROM competition_applications a
JOIN users u ON u.id=a.user_id WHERE a.competition_id=:cid AND a.status='admitted' ORDER BY a.id""",cid=self.c.id)
        assignments=await rows(self.s,"""SELECT j.application_id,j.criteria,CASE WHEN j.finalized THEN j.scores ELSE NULL END AS scores,j.finalized
FROM competition_jury_assignments j JOIN competition_applications a ON a.id=j.application_id AND a.competition_id=j.competition_id
WHERE j.competition_id=:cid AND a.status='admitted' ORDER BY j.application_id,j.id""",cid=self.c.id)
        grouped={}
        for j in assignments:grouped.setdefault(j['application_id'],[]).append(j)
        summary={'admitted':len(apps),'ready':0,'unassigned':0,'incomplete':0,'invalid':0,
                 'pending_review':statuses.get('submitted',0)+statuses.get('under_review',0),'drafts':statuses.get('draft',0)}
        ready=[];waiting=[];by_id={}
        for app in apps:
            js=grouped.get(app['id'],[])
            finalized=sum(j['finalized'] is True for j in js)
            row={'application_id':app['id'],'work_code':'work-'+hashlib.sha256(app['id'].encode()).hexdigest()[:12],
                 'full_name':app['full_name'],'organization_name':app['organization_name'],
                 'assigned':len(js),'finalized':finalized,'rank':None,'score':None,'maximum':None}
            if not js:state='unassigned'
            elif finalized!=len(js):state='incomplete'
            else:
                value=self._result_assessment_totals(js, expected_criteria)
                if value is None:state='invalid'
                else:
                    state='ready';row['score'],row['maximum']=value
            row['state']=state;summary[state]+=1;by_id[app['id']]=row
            (ready if state=='ready' else waiting).append(row)
        snapshot=self.config['published_results']
        if snapshot is not None:
            # Publication is immutable: display its saved scores and places, not a recalculation.
            if not synthetic:validate_result_snapshot(snapshot, synthetic, expected_criteria)
            if not isinstance(snapshot,dict) or snapshot.get('method')!=method or not isinstance(snapshot.get('rows'),list):
                fail(409,'results.invalid_published_snapshot')
            published_rows=[];seen=set()
            for item in snapshot['rows']:
                if (not isinstance(item,dict) or item.get('application_id') not in by_id
                        or item['application_id'] in seen or item.get('work_code')!=by_id[item['application_id']]['work_code']
                        or not isinstance(item.get('score'),str) or not re.fullmatch(r'[0-9]+[.][0-9]{2}',item['score'])
                        or type(item.get('rank')) is not int or item['rank']<1):
                    fail(409,'results.invalid_published_snapshot')
                seen.add(item['application_id'])
                published_rows.append({**by_id[item['application_id']],'score':item['score'],'rank':item['rank'],'state':'published',**({'maximum':maximum} if not synthetic else {})})
            if seen!=set(by_id):fail(409,'results.invalid_published_snapshot')
            table=published_rows
        else:table=self._rank_result_rows(ready)+waiting
        return {'method':method,'synthetic':synthetic,'kind':'committee-progress',
                'stage':self.c.status,'published':snapshot is not None,'summary':summary,
                'can_publish':self.c.status=='final' and snapshot is None and summary['ready']>0
                    and summary['ready']==summary['admitted'] and summary['pending_review']==0
                    and (synthetic or self.config['applications_enabled'] is False),
                'rows':table}

    async def calculate_results(self):
        await self.require(COMMITTEE)
        synthetic=self.config['synthetic']
        method=result_method(synthetic)
        expected_criteria = None if synthetic else self.config['criteria']
        if not synthetic:
            operational_score_maximum(expected_criteria)
        if self.c.status not in ('final','closed','archived'):fail(409,'results.final_stage_required')
        apps=await rows(self.s,"SELECT id FROM competition_applications WHERE competition_id=:cid AND status='admitted' ORDER BY id",cid=self.c.id)
        scores=[]
        for app in apps:
            assignments=await rows(self.s,'SELECT criteria,scores,finalized FROM competition_jury_assignments WHERE application_id=:aid AND competition_id=:cid',aid=app['id'],cid=self.c.id)
            if not assignments or any(not j['finalized'] for j in assignments):fail(409,'results.assessment_incomplete')
            value=self._result_assessment_totals(assignments, expected_criteria)
            if value is None:fail(409,'results.invalid_assessment')
            score,_=value
            scores.append({'application_id':app['id'],'work_code':'work-'+hashlib.sha256(app['id'].encode()).hexdigest()[:12],'score':str(score)})
        self._rank_result_rows(scores)
        return {'method':method,'synthetic':synthetic,'notice':'ТЕСТОВЫЕ РЕЗУЛЬТАТЫ — не официальный итог конкурса' if synthetic else '', 'rows':scores}

    async def publish(self,key):
        await self.require(COMMITTEE)
        synthetic=self.config['synthetic']
        method=result_method(synthetic)
        if not synthetic:
            operational_score_maximum(self.config['criteria'])
        old=await self.replay(key,'publish_results',{})
        if old is not None:return old
        if self.c.status!='final' or self.config['published_results'] is not None:fail(409,'results.already_published_or_wrong_stage')
        if not synthetic:
            progress=await self.committee_results_progress()
            if not progress['can_publish']:fail(409,'results.publication_not_ready')
        result=await self.calculate_results()
        if not result['rows']:fail(409,'results.no_admitted_applications')
        await self.s.execute(text('UPDATE competition_workspace_settings SET published_results=CAST(:result AS jsonb),version=version+1,updated_at=clock_timestamp() WHERE competition_id=:cid'),dict(result=json.dumps(result),cid=self.c.id))
        self.config['version']+=1
        return await self.event(key,'publish_results',{},result,after=result)

    async def own_result(self):
        app=await self.own_application()
        result=self.config['published_results']
        if self.config['synthetic'] is False:
            validate_result_snapshot(result, False, self.config['criteria'])
        own=next((x for x in result['rows'] if app and x['application_id']==app.id),None) if result else None
        history=await rows(self.s,"SELECT kind,occurred_at,after_snapshot FROM competition_workflow_events WHERE competition_id=:cid AND subject_id=:aid AND kind='application_review' ORDER BY occurred_at",cid=self.c.id,aid=app.id if app else '')
        return {'published':result is not None,'synthetic':self.config['synthetic'],'result':own,'review_history':history}

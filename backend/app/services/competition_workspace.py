"""Local-only competition workspace. All writes serialize Competition -> Users.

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
CRITERIA = [{'code': 'clarity', 'label': 'ТЕСТ: ясность', 'max': 10},
            {'code': 'method', 'label': 'ТЕСТ: методика', 'max': 10},
            {'code': 'presentation', 'label': 'ТЕСТ: представление', 'max': 10}]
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
        if (self.c.status!='registration' or not self.c.applications_open_at or not self.c.applications_close_at
                or not self.c.applications_open_at<=now<self.c.applications_close_at):
            fail(409, 'competition.registration_closed')

    def view_config(self):
        return jsonable({k:getattr(self.c,k) for k in ('id','slug','title','status','timezone','applications_open_at','applications_close_at','active_consent_revision_id')} | {
            'version':self.config['version'],'synthetic':True,'criteria':self.config['criteria'],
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
        return {'configuration':self.view_config(),'roles':roles,'memberships':own,
                'registration_form':registration_form,
                'can_manage':COMMITTEE in roles,'can_participate':PARTICIPANT in roles,'can_assess':EXPERT in roles,
                'notice':'Тестовый локальный конкурс. Согласие, критерии и результаты — демонстрационные.'}

    async def create(self,payload,key):
        if getattr(self, '_runtime_profile', None) != 'full-local-v1':
            fail(409, 'competition.operational_creation_not_qualified')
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
            self.c=(await self.s.execute(select(Competition).where(Competition.id==result['id']))).scalar_one()
            for k,v in fields.items():setattr(self.c,k,v)
        else:
            self.c=Competition(slug=self.slug,status='draft',**fields);self.s.add(self.c);await self.s.flush()
        await self.s.execute(text('INSERT INTO competition_workspace_settings(competition_id,version,synthetic,criteria) VALUES(:cid,1,true,CAST(:criteria AS jsonb))'),dict(cid=self.c.id,criteria=json.dumps(CRITERIA)))
        self.config={'version':1,'synthetic':True,'criteria':CRITERIA,'published_results':None}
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
        if current!='draft' and any(getattr(self.c,k)!=v for k,v in fields.items()):
            fail(409,'competition.settings_frozen_after_open')
        if target=='registration' and (not fields['applications_open_at'] or not self.c.active_consent_revision_id):
            fail(409,'competition.period_and_consent_required')
        if target == 'registration' and self.config['synthetic'] is False:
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
            now = (await self.s.execute(select(func.clock_timestamp()))).scalar_one()
            if not fields['applications_open_at'] <= now < fields['applications_close_at']:
                fail(409, 'competition.registration_closed')
        if target=='final':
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
        await self.s.execute(text('UPDATE competition_workspace_settings SET version=version+1,updated_at=clock_timestamp() WHERE competition_id=:cid'),{'cid':self.c.id})
        self.config['version']+=1
        response=self.view_config()
        return await self.event(key,'configuration',payload,response,before=before,after=response)

    async def request_membership(self,role,key):
        if role != PARTICIPANT:fail(403,'membership.staff_self_request_forbidden')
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
          AND m.role_code = 'competition_participant'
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
            and member["role_code"] == "competition_participant"
        ):
            review = await self.registration_review_checks(
                mid, member["user_id"]
            )

            # Preserve pre-existing memberships without a form.
            # A linked but incomplete or invalid form must fail closed.
            if (self.config["synthetic"] is False or review["has_form"]) and not (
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
        return {'revision_id':r.id,'version':r.version,'content':r.content.decode(),'sha256':r.content_sha256,'synthetic':True,'accepted':bool(accepted)}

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
        allowed=(app.user_id==self.actor_id and await self.has(PARTICIPANT)) or await self.has(COMMITTEE)
        if not allowed and await self.has(EXPERT):
            allowed=bool(await rows(self.s,'SELECT id FROM competition_jury_assignments WHERE application_id=:aid AND competition_id=:cid AND expert_user_id=:uid',aid=app.id,cid=self.c.id,uid=self.actor_id))
        if not allowed:fail(404,'material.not_found')
        path=self.material_path(v.storage_key,app.id)
        if not path.is_file():fail(503,'material.content_unavailable')
        body=path.read_bytes()
        if len(body)!=v.size_bytes or hashlib.sha256(body).hexdigest()!=v.sha256:fail(503,'material.integrity_failed')
        return body,v.original_filename

    async def material_versions(self,mid):
        material=await self.s.get(CompetitionMaterial,mid)
        if not material or material.competition_id!=self.c.id:fail(404,'material.not_found')
        app=await self.s.get(CompetitionApplication,material.application_id)
        own=app.user_id==self.actor_id and await self.has(PARTICIPANT)
        staff=await self.has(COMMITTEE)
        expert=await self.has(EXPERT) and bool(await rows(self.s,'SELECT id FROM competition_jury_assignments WHERE application_id=:aid AND competition_id=:cid AND expert_user_id=:uid',aid=app.id,cid=self.c.id,uid=self.actor_id))
        if not (own or staff or expert):fail(404,'material.not_found')
        return await rows(self.s,'''SELECT v.id,v.version_number,v.original_filename,v.size_bytes,v.sha256,v.technical_status,v.created_at,(v.validation_result->'preview'->>'page_count') AS page_count
FROM competition_material_versions v WHERE v.material_id=:mid AND v.application_id=:aid AND v.competition_id=:cid ORDER BY version_number''',mid=mid,aid=app.id,cid=self.c.id)

    async def submit(self,expected,key):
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
        return await rows(self.s,'''SELECT a.id,a.user_id,a.status,a.version,a.position,a.organization_name,a.municipality,u.full_name,u.email
FROM competition_applications a JOIN users u ON u.id=a.user_id WHERE a.competition_id=:cid
AND (CAST(:status AS text) IS NULL OR a.status=:status) AND (u.full_name ILIKE :q OR u.email ILIKE :q OR a.organization_name ILIKE :q)
ORDER BY a.created_at,a.id LIMIT 200''',cid=self.c.id,status=status,q='%'+query+'%')

    async def application_detail(self,aid):
        app=(await self.s.execute(select(CompetitionApplication).where(CompetitionApplication.id==aid,CompetitionApplication.competition_id==self.c.id))).scalar_one_or_none()
        if not app:fail(404,'application.not_found')
        committee=await self.has(COMMITTEE)
        assigned=await self.has(EXPERT) and bool(await rows(self.s,'SELECT id FROM competition_jury_assignments WHERE competition_id=:cid AND application_id=:aid AND expert_user_id=:uid',cid=self.c.id,aid=aid,uid=self.actor_id))
        if not committee and not assigned:fail(404,'application.not_found')
        return {'application':self.app_view(app),'materials':await self.material_list(app)}

    async def review_application(self,aid,payload,key):
        await self.require(COMMITTEE);old=await self.replay(key,'application_review',{'id':aid,**payload})
        if old is not None:return old
        if self.c.status!='review':fail(409,'competition.review_stage_required')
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
        if self.c.status!='review' or not await self.has(EXPERT,expert_id):fail(409,'jury.active_expert_and_review_required')
        app=(await self.s.execute(select(CompetitionApplication).where(CompetitionApplication.id==aid,CompetitionApplication.competition_id==self.c.id))).scalar_one_or_none()
        if not app or app.status!='admitted':fail(409,'jury.admitted_application_required')
        if app.user_id==expert_id:fail(403,'jury.self_assessment_forbidden')
        jid=str(uuid4())
        await self.s.execute(text('''INSERT INTO competition_jury_assignments(id,competition_id,application_id,applicant_user_id,expert_user_id,assigned_by_user_id,criteria)
VALUES(:id,:cid,:aid,:applicant,:expert,:actor,CAST(:criteria AS jsonb))'''),dict(id=jid,cid=self.c.id,aid=aid,applicant=app.user_id,expert=expert_id,actor=self.actor_id,criteria=json.dumps(self.config['criteria'])))
        return await self.event(key,'jury_assignment',payload,{'id':jid,'version':1},subject=jid)

    async def assignments(self):
        await self.require(EXPERT)
        return await rows(self.s,'SELECT id,application_id,criteria,scores,comment,version,finalized FROM competition_jury_assignments WHERE competition_id=:cid AND expert_user_id=:uid ORDER BY id',cid=self.c.id,uid=self.actor_id)

    async def score(self,jid,payload,key):
        await self.require(EXPERT);old=await self.replay(key,'jury_score',{'id':jid,**payload})
        if old is not None:return old
        if self.c.status!='review':fail(409,'jury.review_stage_required')
        found=await rows(self.s,'SELECT * FROM competition_jury_assignments WHERE id=:id AND competition_id=:cid AND expert_user_id=:uid FOR UPDATE',id=jid,cid=self.c.id,uid=self.actor_id)
        if not found:fail(404,'jury.assignment_not_found')
        j=found[0]
        if j['finalized'] or j['version']!=payload['expected_version']:fail(409,'jury.version_or_finalized_conflict')
        scores=payload['scores'];criteria={c['code']:c['max'] for c in j['criteria']}
        if set(scores)!=set(criteria) or any(type(v) is not int or not 0<=v<=criteria[k] for k,v in scores.items()):fail(422,'jury.score_range')
        await self.s.execute(text('UPDATE competition_jury_assignments SET scores=CAST(:scores AS jsonb),comment=:comment,finalized=:finalized,version=version+1,updated_at=clock_timestamp() WHERE id=:id'),dict(scores=json.dumps(scores),comment=payload.get('comment',''),finalized=payload['finalized'],id=jid))
        response={'id':jid,'scores':scores,'finalized':payload['finalized'],'version':j['version']+1}
        return await self.event(key,'jury_score',{'id':jid,**payload},response,subject=jid,after=response)

    async def calculate_results(self):
        await self.require(COMMITTEE)
        if self.config['synthetic'] is not True:
            fail(409, 'competition.operational_results_not_qualified')
        if self.c.status not in ('final','closed','archived'):fail(409,'results.final_stage_required')
        apps=await rows(self.s,"SELECT id FROM competition_applications WHERE competition_id=:cid AND status='admitted' ORDER BY id",cid=self.c.id)
        scores=[]
        for app in apps:
            assignments=await rows(self.s,'SELECT scores,finalized FROM competition_jury_assignments WHERE application_id=:aid AND competition_id=:cid',aid=app['id'],cid=self.c.id)
            if not assignments or any(not j['finalized'] for j in assignments):fail(409,'results.assessment_incomplete')
            score=(sum(Decimal(sum(j['scores'].values())) for j in assignments)/len(assignments)).quantize(Decimal('.01'),rounding=ROUND_HALF_UP)
            scores.append({'application_id':app['id'],'work_code':'work-'+hashlib.sha256(app['id'].encode()).hexdigest()[:12],'score':str(score)})
        scores.sort(key=lambda x:(-Decimal(x['score']),x['application_id']))
        previous=None;rank=0
        for row in scores:
            if row['score']!=previous:rank+=1
            previous=row['score'];row['rank']=rank
        return {'method':'local-demo-mean-v1','synthetic':True,'notice':'ТЕСТОВЫЕ РЕЗУЛЬТАТЫ — не официальный итог конкурса','rows':scores}

    async def publish(self,key):
        await self.require(COMMITTEE)
        if self.config['synthetic'] is not True:
            fail(409, 'competition.operational_results_not_qualified')
        old=await self.replay(key,'publish_results',{})
        if old is not None:return old
        if self.c.status!='final' or self.config['published_results'] is not None:fail(409,'results.already_published_or_wrong_stage')
        result=await self.calculate_results()
        if not result['rows']:fail(409,'results.no_admitted_applications')
        await self.s.execute(text('UPDATE competition_workspace_settings SET published_results=CAST(:result AS jsonb),version=version+1,updated_at=clock_timestamp() WHERE competition_id=:cid'),dict(result=json.dumps(result),cid=self.c.id))
        self.config['version']+=1
        return await self.event(key,'publish_results',{},result,after=result)

    async def own_result(self):
        app=await self.own_application()
        result=self.config['published_results']
        own=next((x for x in result['rows'] if app and x['application_id']==app.id),None) if result else None
        history=await rows(self.s,"SELECT kind,occurred_at,after_snapshot FROM competition_workflow_events WHERE competition_id=:cid AND subject_id=:aid AND kind='application_review' ORDER BY occurred_at",cid=self.c.id,aid=app.id if app else '')
        return {'published':result is not None,'synthetic':True,'result':own,'review_history':history}

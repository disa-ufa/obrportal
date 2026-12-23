"""Versioned local workspace endpoints; never mount the legacy broad routers."""
import asyncio
import json
import logging
import re
from datetime import datetime
from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.api.v1.auth import get_current_user
from app.db.session import get_db
from app.schemas.competition import CompetitionDraftPut
from app.services.competition_application_rules import CompetitionValidationError
from app.services.competition_material_operations import MaterialOperationError
from app.services.competition_workspace import Workspace, enabled, jsonable

from app.services import competition_material_dispatch as dispatch
from app.services import competition_package_submission as package_submission

router=APIRouter(tags=['competition-workspace'])


class Strict(BaseModel):
    model_config=ConfigDict(extra='forbid')


class Configuration(Strict):
    expected_version:int=Field(ge=1,strict=True)
    title:str=Field(min_length=1,max_length=512)
    timezone:str=Field(min_length=1,max_length=64)
    status:Literal['draft','registration','review','final','closed','archived']
    applications_enabled:bool|None=Field(default=None,strict=True)
    applications_open_at:datetime|None=None
    applications_close_at:datetime|None=None


class MembershipRequest(Strict):
    role:Literal['competition_participant']='competition_participant'


class CreateCompetition(Strict):
    slug:str=Field(pattern=r'^[a-z0-9][a-z0-9-]{0,119}$')
    title:str=Field(min_length=1,max_length=512)
    timezone:str=Field(min_length=1,max_length=64)
    applications_open_at:datetime|None=None
    applications_close_at:datetime|None=None


class ExpertAppointment(Strict):
    user_id:str=Field(min_length=1,max_length=128)
    reason:str=Field(default='',max_length=2048)


class MembershipDecision(Strict):
    expected_version:int=Field(ge=1,strict=True)
    state:Literal['approved','rejected','revoked']
    reason:str=Field(default='',max_length=2048)


class Consent(Strict):
    accepted:bool=Field(strict=True)
    revision_id:str=Field(min_length=1,max_length=128)


class Version(Strict):
    expected_version:int=Field(ge=1,strict=True)


class ApplicationReview(Version):
    status:Literal['admitted','rejected']
    reason:str=Field(default='',max_length=2048)


class Assignment(Strict):
    expert_id:str=Field(min_length=1,max_length=128)


class Scores(Version):
    scores:dict[str,Annotated[int,Field(strict=True,ge=0,le=10)]]
    finalized:bool=Field(strict=True)
    comment:str=Field(default='',max_length=2048)


def key(request:Request):
    values=request.headers.getlist('idempotency-key')
    if len(values)!=1 or not re.fullmatch(r'[A-Za-z0-9._:-]{16,128}',values[0]):
        raise HTTPException(422,'competition.idempotency_key_required')
    return values[0]


async def context(slug:str,user=Depends(get_current_user),session=Depends(get_db)):
    # One reviewed local workspace fence avoids cross-contest multi-user lock inversions.
    try:
        if not await enabled(session):raise HTTPException(503,'competition.workspace_not_enabled')
        await session.execute(text("SET LOCAL lock_timeout='3s'"))
        await session.execute(text("SELECT pg_advisory_xact_lock(hashtext('obrportal.competition.full-local-v1'))"))
        workspace=await Workspace(session,user.id,slug).open(write=True)
        yield workspace
    except DBAPIError as exc:
        if getattr(exc.orig, 'sqlstate', None) == '55P03':
            raise HTTPException(503, 'competition.temporarily_busy') from None
        raise
    finally:
        await session.rollback()


async def read_context(slug:str,user=Depends(get_current_user),session=Depends(get_db)):
    # Explicit read-only routes: no global write fence or row locks.
    # The existing role and workspace activation checks remain in Workspace.open.
    try:
        workspace=await Workspace(session,user.id,slug).open(write=False, read_only=True)
        yield workspace
    except DBAPIError as exc:
        if getattr(exc.orig, 'sqlstate', None) == '55P03':
            raise HTTPException(503, 'competition.temporarily_busy') from None
        raise
    finally:
        await session.rollback()


async def perform(workspace,call):
    try:
        result=await call
        await workspace.s.commit()
        return jsonable(result)
    except HTTPException:
        await workspace.s.rollback();raise
    except (CompetitionValidationError,MaterialOperationError) as exc:
        await workspace.s.rollback();raise HTTPException(getattr(exc,'status',409),exc.code) from None
    except (IntegrityError,DBAPIError) as exc:
        logging.getLogger(__name__).warning('Competition transaction refused: %s',getattr(exc.orig,'sqlstate','database_error'))
        await workspace.s.rollback();raise HTTPException(409,'competition.transaction_conflict_reload_or_retry_same_key') from None
    except Exception:
        await workspace.s.rollback();raise HTTPException(503,'competition.operation_incomplete_retry_same_key') from None


@router.get('/competition-workspace/capabilities')
async def capabilities(session=Depends(get_db)):
    from app.services.competition_workspace import runtime_profile

    profile = await runtime_profile(session)

    return {
        'enabled': profile is not None,
        'profile': profile or 'full-local-v1',
        'synthetic': profile != 'full-operational-v1',
    }


@router.post('/competition-workspace/competitions')
async def create_competition(payload:CreateCompetition,k=Depends(key),user=Depends(get_current_user),session=Depends(get_db)):
    try:
        if not await enabled(session):raise HTTPException(503,'competition.workspace_not_enabled')
        await session.execute(text("SELECT pg_advisory_xact_lock(hashtext('obrportal.competition.full-local-v1'))"))
        w=await Workspace(session,user.id,payload.slug).open(write=True,allow_missing=True)
        return await perform(w,w.create(payload.model_dump(exclude={'slug'}),k))
    finally:await session.rollback()


@router.get('/competitions/{slug}/public-configuration')
async def public_configuration(slug:str,session=Depends(get_db)):
    from app.services.competition_workspace import rows, runtime_profile

    profile = await runtime_profile(session)

    if profile is None:
        raise HTTPException(404,'competition.workspace_not_enabled')

    synthetic = profile == 'full-local-v1'

    found = await rows(
        session,
        'SELECT c.slug,c.title,c.status,c.timezone,'
        'c.applications_open_at,c.applications_close_at,s.applications_enabled,clock_timestamp() AS evaluated_at '
        'FROM competitions c '
        'JOIN competition_workspace_settings s ON s.competition_id=c.id '
        'WHERE c.slug=:slug AND s.synthetic=:synthetic',
        slug=slug,
        synthetic=synthetic,
    )

    return {
        'configured': bool(found),
        'configuration': jsonable(found[0]) if found else None,
        'synthetic': synthetic,
    }


@router.get('/competitions/{slug}/workspace')
async def overview(w=Depends(read_context)):
    return await w.overview()


@router.put('/competitions/{slug}/workspace/configuration')
async def configure(payload:Configuration,k=Depends(key),w=Depends(context)):
    # Preserve the old request fingerprint when an older client omits the switch.
    fields = payload.model_dump(exclude={'applications_enabled'} if 'applications_enabled' not in payload.model_fields_set else set())
    return await perform(w,w.configure(fields,k))


@router.post('/competitions/{slug}/workspace/test-consent')
async def test_consent(k=Depends(key),w=Depends(context)):
    return await perform(w,w.install_test_consent(k))


@router.post('/competitions/{slug}/workspace/memberships')
async def request_membership(payload:MembershipRequest,k=Depends(key),w=Depends(context)):
    if w.slug == 'distant-teacher':
        raise HTTPException(
            409,
            'competition.registration_form_required',
        )
    return await perform(w,w.request_membership(payload.role,k))


@router.get('/competitions/{slug}/workspace/expert-candidates')
async def expert_candidates(q:str='',w=Depends(context)):
    return await w.expert_candidates(q)


@router.post('/competitions/{slug}/workspace/expert-memberships')
async def appoint_expert(payload:ExpertAppointment,k=Depends(key),w=Depends(context)):
    return await perform(w,w.appoint_expert(payload.model_dump(),k))


@router.get('/competitions/{slug}/workspace/memberships')
async def memberships(w=Depends(context)):
    return await w.membership_list()


@router.put('/competitions/{slug}/workspace/memberships/{mid}')
async def decide(mid:str,payload:MembershipDecision,k=Depends(key),w=Depends(context)):
    return await perform(w,w.decide_membership(mid,payload.model_dump(),k))


@router.get('/competitions/{slug}/workspace/memberships/{mid}/history')
async def membership_history(mid:str,w=Depends(context)):
    return await w.member_history(mid)


@router.get('/competitions/{slug}/workspace/application')
async def application(w=Depends(read_context)):
    return w.app_view(await w.own_application())


@router.put('/competitions/{slug}/workspace/application/draft')
async def draft(payload:CompetitionDraftPut,k=Depends(key),w=Depends(context)):
    return await perform(w,w.draft(payload.model_dump(exclude_unset=True),k))


@router.get('/competitions/{slug}/workspace/consent')
async def consent(w=Depends(read_context)):
    return await w.consent_view()


@router.post('/competitions/{slug}/workspace/application/consent')
async def accept(payload:Consent,k=Depends(key),w=Depends(context)):
    return await perform(w,w.accept_consent(payload.model_dump(),k))


@router.get('/competitions/{slug}/workspace/materials')
async def materials(w=Depends(read_context)):
    return await w.material_list()


@router.post('/competitions/{slug}/workspace/materials')
async def upload(request:Request,filename:str,slot:str,expected_version:int,k=Depends(key),w=Depends(context)):
    if w.slug=='distant-teacher' and slot in {
        'video_profile','package_v1_video_profile'
    }:
        raise HTTPException(422,'package.video_link_only')

    if dispatch.configured():
        try:
            result=await dispatch.upload(w,request,filename,slot,expected_version,k)
            return Response(json.dumps(result),status_code=202,media_type='application/json')
        except (dispatch.finalizer.PackageFinalizationError,dispatch.policy.PackagePolicyError) as exc:
            raise HTTPException(getattr(exc,'status',422),exc.code) from None
    if request.headers.get('content-type','').split(';')[0]!='text/plain':raise HTTPException(415,'material.only_test_utf8_text_allowed')
    async def bounded():
        body=bytearray()
        async for part in request.stream():
            if len(body)+len(part)>1024*1024:raise HTTPException(413,'material.file_too_large')
            body.extend(part)
        return bytes(body)
    try:body=await asyncio.wait_for(bounded(),10)
    except TimeoutError:raise HTTPException(408,'material.upload_timeout') from None
    return await perform(w,w.upload(filename,slot,expected_version,body,k))


@router.get('/competitions/{slug}/workspace/materials/{mid}/versions')
async def material_versions(mid:str,w=Depends(read_context)):
    return await w.material_versions(mid)


@router.get('/competitions/{slug}/workspace/material-versions/{vid}/content')
async def download(vid:str,w=Depends(context)):
    if dispatch.configured():
        response=await dispatch.content(w,vid)
        if response is not None: return response
    body,name=await w.download(vid)
    return Response(body,media_type='text/plain',headers={'Content-Disposition':"attachment; filename*=UTF-8''"+quote(name,safe=''),'X-Content-Type-Options':'nosniff','Content-Security-Policy':"default-src 'none'",'Cache-Control':'no-store'})


@router.post('/competitions/{slug}/workspace/application/submit')
async def submit(payload:Version,k=Depends(key),w=Depends(context)):
    if dispatch.configured():
        return await perform(w,package_submission.submit(w,payload.expected_version,k))
    return await perform(w,w.submit(payload.expected_version,k))


@router.get('/competitions/{slug}/workspace/applications')
async def applications(q:str='',status:str|None=None,w=Depends(context)):
    return await w.applications(q[:200],status)


@router.get('/competitions/{slug}/workspace/applications/{aid}')
async def application_detail(aid:str,view:Literal['default','expert']='default',w=Depends(context)):
    return await w.application_detail(aid,expert_view=view=='expert')


@router.put('/competitions/{slug}/workspace/applications/{aid}/review')
async def review(aid:str,payload:ApplicationReview,k=Depends(key),w=Depends(context)):
    return await perform(w,w.review_application(aid,payload.model_dump(),k))


@router.post('/competitions/{slug}/workspace/applications/{aid}/assignments')
async def assign(aid:str,payload:Assignment,k=Depends(key),w=Depends(context)):
    return await perform(w,w.assign(aid,payload.expert_id,k))


@router.get('/competitions/{slug}/workspace/assignments')
async def assignments(w=Depends(context)):
    return await w.assignments()


@router.put('/competitions/{slug}/workspace/assignments/{jid}')
async def score(jid:str,payload:Scores,k=Depends(key),w=Depends(context)):
    return await perform(w,w.score(jid,payload.model_dump(),k))


@router.get('/competitions/{slug}/workspace/results/preview')
async def preview(w=Depends(context),progress:bool=False):
    if progress:return await w.committee_results_progress()
    return await w.calculate_results()


@router.post('/competitions/{slug}/workspace/results/publish')
async def publish(k=Depends(key),w=Depends(context)):
    return await perform(w,w.publish(k))


@router.get('/competitions/{slug}/workspace/result')
async def own_result(w=Depends(context)):
    return await w.own_result()


@router.get('/competitions/{slug}/workspace/result/document')
async def result_document(w=Depends(context)):
    result=await w.own_result()
    if result['synthetic'] is not True:raise HTTPException(404,'results.official_document_not_qualified')
    if not result['result']:raise HTTPException(404,'results.not_published')
    content='ТЕСТОВЫЙ ДОКУМЕНТ — НЕ ОФИЦИАЛЬНЫЙ ДИПЛОМ\nЛокальная демонстрация ОбрПортала\n'+json.dumps(result['result'],ensure_ascii=False,indent=2)
    return Response(content.encode(),media_type='text/plain',headers={'Content-Disposition':'attachment; filename="TEST-competition-result.txt"','Cache-Control':'no-store','X-Content-Type-Options':'nosniff'})


@router.get('/competitions/{slug}/published-results')
async def published(slug:str,session=Depends(get_db)):
    from app.services.competition_workspace import runtime_profile, rows, validate_result_snapshot
    profile=await runtime_profile(session)
    if profile not in ('full-local-v1','full-operational-v1'):
        raise HTTPException(404,'results.unavailable')
    synthetic=profile=='full-local-v1'
    found=await rows(session,'SELECT s.published_results,s.criteria,c.status FROM competition_workspace_settings s JOIN competitions c ON c.id=s.competition_id WHERE c.slug=:slug AND s.synthetic=:synthetic',slug=slug,synthetic=synthetic)
    result=found[0]['published_results'] if found else None
    if not synthetic:
        if result is not None and found[0]['status'] not in ('final','closed','archived'):
            raise HTTPException(409,'results.invalid_published_snapshot')
        if result is not None:
            validate_result_snapshot(result, synthetic, found[0]['criteria'])
    return {'published':result is not None,'synthetic':synthetic,'method':result['method'] if result else None,
            'rows':[{k:r[k] for k in ('work_code','score','rank')} for r in result['rows']] if result else []}

# Authenticated registration for the distant-teacher contest.
# Reuses the existing workspace authentication and transaction fence.

from app.api.v1.auth import write_audit_event
from app.api.v1.competition_registration import current_rules as registration_rules
from app.services import competition_registration as registration_service
from app.services.competition_registration_local import registration_email_allowed, local_operational_mode


class ExistingRegistrationRequest(Strict):
    requested_role: Literal["competition_participant", "competition_expert"] = "competition_participant"
    last_name: str = Field(min_length=1, max_length=128)
    first_name: str = Field(min_length=1, max_length=128)
    middle_name: str | None = Field(default=None, max_length=128)
    phone: str | None = Field(default=None, min_length=5, max_length=32)

    municipality: str = Field(min_length=1, max_length=255)
    organization_name: str = Field(min_length=1, max_length=512)
    position: str = Field(min_length=1, max_length=255)

    terms_accepted: Literal[True]
    personal_data_consent: Literal[True]

    consent_revision_id: str = Field(min_length=1, max_length=128)
    consent_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    rules_reference: str = Field(min_length=1, max_length=512)
    rules_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


def require_registration_scope(w):
    if w.slug != registration_service.SLUG:
        raise HTTPException(
            404,
            "competition.registration_not_configured",
        )


@router.get('/competitions/{slug}/workspace/registration')
async def account_registration_status(
    requested_role: Literal["competition_participant", "competition_expert"] = "competition_participant",
    w=Depends(context),
):

    require_registration_scope(w)

    reg = registration_service

    config = await reg.registration_context(w.s)

    period_open = await reg.registration_open(
        w.s, config
    )

    membership = await reg.one(w.s, """
        SELECT id, state, version
        FROM public.competition_memberships
        WHERE competition_id=:cid
          AND user_id=:uid
          AND role_code=:role
    """,
        cid=config["id"],
        uid=w.actor_id,
        role=requested_role,
    )

    # Preserve the existing one-active-intent-per-contest/user contract.
    submitted_intent = await reg.one(w.s, """
        SELECT requested_role
        FROM public.competition_registration_intents
        WHERE competition_id=:cid AND user_id=:uid AND status='submitted'
    """, cid=config["id"], uid=w.actor_id)

    blockers = []

    if not w.user.is_active or not w.user.is_email_verified:
        blockers.append("verified_account_required")

    email = w.user.email or ""

    if not registration_email_allowed(email):
        blockers.append("synthetic_email_required")

    if membership is not None or submitted_intent is not None:
        blockers.append("already_requested")

    if not reg.settings.public_registration_enabled:
        blockers.append("registration_disabled")

    if not period_open:
        blockers.append("registration_closed")

    rules = await registration_rules(w.s, config)

    accepted = await reg.current_documents(
        w.s, config, rules
    )

    documents = None

    if accepted is None:
        blockers.append("documents_unavailable")

    else:

        consent = await reg.one(w.s, """
            SELECT content
            FROM public.competition_consent_revisions
            WHERE id=:id AND competition_id=:cid
        """,
            id=accepted.consent_revision_id,
            cid=config["id"],
        )

        if consent is None:
            raise HTTPException(
                409,
                "competition.registration_documents_unavailable",
            )

        documents = {
            "consent_revision_id": accepted.consent_revision_id,
            "consent_sha256": accepted.consent_sha256,
            "consent_text": bytes(consent["content"]).decode("utf-8"),
            "rules_reference": accepted.rules_reference,
            "rules_sha256": accepted.rules_sha256,
            "rules_text": rules.content.decode("utf-8"),
            "test_only": bool(config["synthetic"] and local_operational_mode()),
        }

    return {
        "available": not blockers,
        "synthetic": config["synthetic"],
        "period_open": period_open,
        "mode": "existing_account",
        "requested_role": requested_role,
        "supported_roles": [reg.PARTICIPANT, reg.EXPERT],
        "submitted_role": submitted_intent["requested_role"] if submitted_intent else None,
        "blockers": blockers,
        "documents": documents,
        "account": {
            "email": email,
        },
        "membership": dict(membership) if membership else None,
    }


@router.post('/competitions/{slug}/workspace/registration')
async def account_registration_submit(
    payload: ExistingRegistrationRequest,
    request: Request,
    w=Depends(context),
):

    require_registration_scope(w)

    reg = registration_service

    accepted = reg.AcceptedDocuments(
        consent_revision_id=payload.consent_revision_id,
        consent_sha256=payload.consent_sha256,
        rules_reference=payload.rules_reference,
        rules_sha256=payload.rules_sha256,
    )

    try:

        result = await reg.submit_existing_registration(
            w.s,
            actor_id=w.actor_id,
            last_name=payload.last_name,
            first_name=payload.first_name,
            middle_name=payload.middle_name,
            phone=payload.phone,
            municipality=payload.municipality,
            organization_name=payload.organization_name,
            position=payload.position,
            accepted_rules=payload.terms_accepted,
            accepted_personal_data=payload.personal_data_consent,
            accepted_documents=accepted,
            requested_role=payload.requested_role,
        )

        if result["status"] == "submitted":

            await write_audit_event(
                w.s,
                action="competition.registration_existing_submitted",
                request=request,
                actor_user_id=w.actor_id,
                entity_type="competition_registration_intent",
                entity_id=result["intent_id"],
                payload={
                    "membership_id": result["membership_id"],
                    "consent_revision_id": accepted.consent_revision_id,
                    "rules_sha256": accepted.rules_sha256,
                },
            )

        await w.s.commit()

        return jsonable(result)

    except HTTPException:
        await w.s.rollback()
        raise

    except ValueError:
        await w.s.rollback()
        raise HTTPException(
            422,
            "competition.registration_invalid_fields",
        ) from None

    except (IntegrityError, DBAPIError):
        await w.s.rollback()
        raise HTTPException(
            409,
            "competition.transaction_conflict_reload_or_retry",
        ) from None

# Registration registry: submitted forms, scoped by requested role.
# Keep membership decisions and registration evidence separate.

from hashlib import sha256 as registration_sha256
from fastapi import Query as RegistrationQuery
from fastapi import Response as RegistrationResponse


REGISTRATION_REGISTRY_FROM = """
    FROM public.competition_registration_intents r
    JOIN public.competition_memberships m
      ON m.id = r.membership_id
     AND m.competition_id = r.competition_id
     AND m.user_id = r.user_id
    WHERE r.competition_id = :cid
      AND r.status = 'submitted'
      AND m.role_code = :requested_role
      AND r.requested_role = m.role_code
"""


async def require_registration_committee(w):

    require_registration_scope(w)

    await w.require("competition_committee")


@router.get(
    '/competitions/{slug}/workspace/registration-forms'
)
async def committee_registration_registry(
    response: RegistrationResponse,
    q: str = RegistrationQuery(default="", max_length=200),
    requested_role: Literal["competition_participant", "competition_expert"] = "competition_participant",
    state: Literal[
        "", "pending", "approved", "rejected", "revoked"
    ] = "",
    limit: int = RegistrationQuery(default=50, ge=1, le=100),
    offset: int = RegistrationQuery(default=0, ge=0),
    w=Depends(context),
):

    await require_registration_committee(w)

    response.headers["Cache-Control"] = "no-store"

    params = {
        "cid": w.c.id,
        "state": state,
        "requested_role": requested_role,
        "q": q.strip(),
        "limit": limit,
        "offset": offset,
    }

    filters = """
      AND (
        CAST(:state AS text) = ''
        OR m.state = :state
      )
      AND (
        CAST(:q AS text) = ''
        OR strpos(
            lower(concat_ws(
                ' ',
                r.last_name,
                r.first_name,
                r.middle_name,
                r.municipality,
                r.organization_name
            )),
            lower(CAST(:q AS text))
        ) > 0
      )
    """

    totals_result = await w.s.execute(
        text("""
            SELECT m.state, count(*) AS total
        """ + REGISTRATION_REGISTRY_FROM + """
            GROUP BY m.state
        """),
        {"cid": w.c.id, "requested_role": requested_role},
    )

    totals = {
        "pending": 0,
        "approved": 0,
        "rejected": 0,
        "revoked": 0,
    }

    for row in totals_result.mappings():

        if row["state"] in totals:
            totals[row["state"]] = row["total"]

    totals["all"] = sum(totals.values())

    filtered_total = (
        await w.s.execute(
            text(
                "SELECT count(*) " +
                REGISTRATION_REGISTRY_FROM +
                filters
            ),
            params,
        )
    ).scalar_one()

    result = await w.s.execute(
        text("""
            SELECT
                r.id,
                r.requested_role,
                r.user_id,
                r.last_name,
                r.first_name,
                r.middle_name,
                r.municipality,
                r.organization_name,
                r.position,
                r.submitted_at,
                m.id AS membership_id,
                m.state AS membership_state,
                m.version AS membership_version
        """ + REGISTRATION_REGISTRY_FROM + filters + """
            ORDER BY r.submitted_at DESC, r.id DESC
            LIMIT :limit OFFSET :offset
        """),
        params,
    )

    return jsonable({
        "requested_role": requested_role,
        "items": [
            dict(row) for row in result.mappings()
        ],
        "totals": totals,
        "filtered_total": filtered_total,
        "limit": limit,
        "offset": offset,
    })


@router.get(
    '/competitions/{slug}/workspace/registration-forms/{intent_id}'
)
async def committee_registration_detail(
    intent_id: str,
    response: RegistrationResponse,
    requested_role: Literal["competition_participant", "competition_expert"] = "competition_participant",
    w=Depends(context),
):

    await require_registration_committee(w)

    response.headers["Cache-Control"] = "no-store"

    result = await w.s.execute(
        text("""
            SELECT
                r.id,
                r.requested_role,
                r.user_id,
                r.last_name,
                r.first_name,
                r.middle_name,
                r.email,
                r.phone,
                r.municipality,
                r.organization_name,
                r.position,
                r.status,
                r.created_at,
                r.accepted_at,
                r.submitted_at,
                r.consent_revision_id,
                r.consent_text_sha256,
                r.rules_document_ref,
                r.rules_text_sha256,
                m.id AS membership_id,
                m.state AS membership_state,
                m.version AS membership_version
        """ + REGISTRATION_REGISTRY_FROM + """
            AND r.id = :intent_id
        """),
        {
            "cid": w.c.id,
            "intent_id": intent_id,
            "requested_role": requested_role,
        },
    )

    row = result.mappings().one_or_none()

    if row is None:
        raise HTTPException(
            404,
            "competition.registration_form_not_found",
        )

    form = dict(row)

    consent_result = await w.s.execute(
        text("""
            SELECT
                id,
                document_id,
                version,
                content_type,
                content,
                content_sha256,
                effective_at,
                approval_document_id,
                publication_mode,
                registered_at,
                revoked_at
            FROM public.competition_consent_revisions
            WHERE id = :rid
              AND competition_id = :cid
        """),
        {
            "rid": form["consent_revision_id"],
            "cid": w.c.id,
        },
    )

    revision = consent_result.mappings().one_or_none()

    consent = None

    if revision is not None:

        consent = dict(revision)

        content = bytes(consent.pop("content"))

        digest = registration_sha256(content).hexdigest()

        verified = (
            digest == consent["content_sha256"]
            and digest == form["consent_text_sha256"]
        )

        consent["integrity_verified"] = verified

        consent["text"] = None

        if (
            verified
            and consent["content_type"] == "text/plain"
        ):
            try:
                consent["text"] = content.decode("utf-8")
            except UnicodeError:
                pass

    # Resolve the exact historical revision accepted by this applicant.
    # Never substitute the competition's current active revision.
    rules = {
        "reference": form["rules_document_ref"],
        "sha256": form["rules_text_sha256"],
        "archived_text_available": False,
        "integrity_verified": False,
        "text": None,
    }

    rules_result = await w.s.execute(
        text("""
            SELECT
                id,
                document_id,
                version,
                content_type,
                content,
                content_sha256,
                effective_at,
                approval_document_id,
                publication_mode,
                registered_at,
                revoked_at
            FROM public.competition_rules_revisions
            WHERE CAST(id AS text) = :rid
              AND competition_id = :cid
        """),
        {
            "rid": form["rules_document_ref"],
            "cid": w.c.id,
        },
    )

    rules_revision = rules_result.mappings().one_or_none()

    if rules_revision is not None:

        metadata = dict(rules_revision)
        content = metadata.pop("content")

        rules.update(metadata)

        if content is not None:

            content = bytes(content)
            digest = registration_sha256(content).hexdigest()

            verified = (
                digest == metadata["content_sha256"]
                and digest == form["rules_text_sha256"]
            )

            rules["integrity_verified"] = verified

            if verified and metadata["content_type"] == "text/plain":
                try:
                    decoded = content.decode("utf-8")
                except UnicodeError:
                    decoded = None

                if decoded is not None and decoded.strip():
                    rules["text"] = decoded
                    rules["archived_text_available"] = True

    history_result = await w.s.execute(
        text("""
            SELECT
                event_type,
                previous_state,
                new_state,
                membership_version,
                occurred_at,
                reason,
                actor_user_id
            FROM public.competition_membership_events
            WHERE membership_id = :mid
              AND competition_id = :cid
            ORDER BY membership_version
        """),
        {
            "mid": form["membership_id"],
            "cid": w.c.id,
        },
    )

    registration_checks = await w.registration_review_checks(
        form["membership_id"],
        form["user_id"],
    )

    return jsonable({
        "form": form,
        "registration_checks": registration_checks,
        "consent": consent,
        "rules": rules,
        "history": [
            dict(event)
            for event in history_result.mappings()
        ],
        "can_decide": (
            form["user_id"] != w.actor_id
            and form["membership_state"] in (
                "pending", "approved"
            )
        ),
    })


# Immutable competition document registry.
# Identifiers below are selected exclusively from a fixed whitelist.

DOCUMENT_ARCHIVE_TABLES = {
    "rules": (
        "competition_rules_revisions",
        "active_rules_revision_id",
    ),
    "consent": (
        "competition_consent_revisions",
        "active_registration_consent_revision_id",
    ),
}

DOCUMENT_REVISION_FIELDS = """
    d.id,
    d.document_id,
    d.version,
    d.content_type,
    d.content_sha256,
    d.effective_at,
    d.approval_document_id,
    d.publication_mode,
    d.approval_details,
    d.registered_by_user_id,
    d.registered_at,
    d.revoked_at,
    d.revoked_by_user_id,
    d.revocation_reason
"""


def document_revision_payload(row):
    """Serialize a revision without exposing raw bytea."""

    result = dict(row)
    content = bytes(result.pop("content"))

    digest = registration_sha256(content).hexdigest()

    verified = digest == result["content_sha256"]

    result["integrity_verified"] = verified
    result["text_available"] = False
    result["text"] = None

    if (
        verified
        and result["content_type"] == "text/plain"
        and 1 <= len(content) <= 262144
    ):
        try:
            decoded = content.decode("utf-8")
        except UnicodeError:
            decoded = None

        if (
            decoded is not None
            and decoded.strip()
            and "\x00" not in decoded
        ):
            result["text_available"] = True
            result["text"] = decoded

    return result


@router.get(
    "/competitions/{slug}/workspace/document-revisions/{kind}"
)
async def committee_document_revisions(
    kind: Literal["rules", "consent"],
    response: RegistrationResponse,
    limit: int = RegistrationQuery(default=25, ge=1, le=100),
    offset: int = RegistrationQuery(default=0, ge=0),
    w=Depends(context),
):
    await require_registration_committee(w)

    response.headers["Cache-Control"] = "no-store"

    table, pointer = DOCUMENT_ARCHIVE_TABLES[kind]

    active = await registration_service.one(
        w.s,
        f"""
            SELECT {pointer} AS active_revision_id
            FROM public.competitions
            WHERE id=:cid
        """,
        cid=w.c.id,
    )

    if active is None:
        raise HTTPException(
            404, "competition.document_scope_not_found"
        )

    result = await w.s.execute(
        text(f"""
            SELECT
                {DOCUMENT_REVISION_FIELDS},
                octet_length(d.content) AS content_bytes,
                COALESCE(
                    d.id=c.{pointer}, FALSE
                ) AS is_active,
                (
                    d.revoked_at IS NULL
                    AND d.effective_at<=clock_timestamp()
                ) AS is_effective
            FROM public.{table} d
            JOIN public.competitions c
              ON c.id=d.competition_id
            WHERE d.competition_id=:cid
            ORDER BY
                is_active DESC,
                d.registered_at DESC,
                d.id DESC
            LIMIT :limit OFFSET :offset
        """),
        {
            "cid": w.c.id,
            "limit": limit + 1,
            "offset": offset,
        },
    )

    items = [
        dict(row)
        for row in result.mappings().all()
    ]

    return jsonable({
        "kind": kind,
        "active_revision_id": active["active_revision_id"],
        "items": items[:limit],
        "limit": limit,
        "offset": offset,
        "has_more": len(items) > limit,
    })


@router.get(
    "/competitions/{slug}/workspace/document-revisions/{kind}/{revision_id}"
)
async def committee_document_revision_detail(
    kind: Literal["rules", "consent"],
    revision_id: str,
    response: RegistrationResponse,
    w=Depends(context),
):
    await require_registration_committee(w)

    response.headers["Cache-Control"] = "no-store"

    table, pointer = DOCUMENT_ARCHIVE_TABLES[kind]

    revision = await registration_service.one(
        w.s,
        f"""
            SELECT
                {DOCUMENT_REVISION_FIELDS},
                d.content,
                octet_length(d.content) AS content_bytes,
                COALESCE(
                    d.id=c.{pointer}, FALSE
                ) AS is_active,
                (
                    d.revoked_at IS NULL
                    AND d.effective_at<=clock_timestamp()
                ) AS is_effective
            FROM public.{table} d
            JOIN public.competitions c
              ON c.id=d.competition_id
            WHERE d.competition_id=:cid
              AND d.id=:rid
        """,
        cid=w.c.id,
        rid=revision_id,
    )

    if revision is None:
        raise HTTPException(
            404, "competition.document_revision_not_found"
        )

    return jsonable({
        "kind": kind,
        "revision": document_revision_payload(revision),
    })


@router.get('/competitions/{slug}/workspace/material-slots')
async def material_slots(w=Depends(read_context)):
    view=package_submission.participant_policy_view()
    view['upload_enabled']=dispatch.configured()
    view['submission_enabled']=package_submission.enabled()
    return view


@router.get('/competitions/{slug}/workspace/material-operations/{operation}')
async def material_operation(operation:str,w=Depends(read_context)):
    return await dispatch.status(w,operation)


@router.get('/competitions/{slug}/workspace/material-versions/{vid}/previews/{page}')
async def material_preview(vid:str,page:int,w=Depends(context)):
    response=await dispatch.content(w,vid,page)
    if response is None: raise HTTPException(404,'material.preview_not_found')
    return response


@router.get('/competitions/{slug}/workspace/material-operations')
async def material_operations(w=Depends(read_context)):
    return await package_submission.operations(w)


@router.get('/competitions/{slug}/workspace/package-readiness')
async def package_readiness(w=Depends(read_context)):
    return await package_submission.completeness(w)


@router.get('/competitions/{slug}/workspace/package-details')
async def package_details(w=Depends(read_context)):
    return await package_submission.details(w)


class PackageDetails(Strict):
    expected_version:int=Field(ge=1)
    value:dict


@router.put('/competitions/{slug}/workspace/package-details')
async def package_details_save(payload:PackageDetails,k=Depends(key),w=Depends(context)):
    return await perform(w,package_submission.save_details(w,payload.model_dump(),k))


@router.post('/competitions/{slug}/workspace/material-versions/{vid}/download-session')
async def material_download_session(vid:str,w=Depends(context)):
    from app.models.competition_material import CompetitionMaterialVersion
    from app.core.config import settings
    import base64,time
    version=await w.s.get(CompetitionMaterialVersion,vid)
    if not version or version.competition_id!=w.c.id or version.technical_status!='ready':
        raise HTTPException(404,'material.not_found')
    await w.require_material_version(version)
    path=f'/api/v1/competitions/{w.slug}/workspace/material-versions/{vid}/download'
    value=dispatch.seal({'uid':w.actor_id,'slug':w.slug,'vid':vid,'expires':int(time.time())+120})
    response=Response(json.dumps({'url':path}),media_type='application/json')
    response.set_cookie('obr_material_download',base64.urlsafe_b64encode(dispatch.canonical(value)).decode(),
        max_age=120,httponly=True,samesite='strict',secure=False,path=path)
    response.headers['Cache-Control']='no-store'
    return response


@router.get('/competitions/{slug}/workspace/material-versions/{vid}/download')
async def material_native_download(slug:str,vid:str,request:Request,session=Depends(get_db)):
    import base64,hmac,time
    try:
        raw=request.cookies.get('obr_material_download','')
        if len(raw)>4096:raise ValueError()
        value=json.loads(base64.urlsafe_b64decode(raw)); data=value['payload']
        if not hmac.compare_digest(dispatch.seal(data)['signature'],value['signature']):raise ValueError()
        if data['slug']!=slug or data['vid']!=vid or data['expires']<time.time():raise ValueError()
    except Exception:raise HTTPException(404,'material.not_found') from None
    try:
        w=await Workspace(session,data['uid'],slug).open(write=False)
        response=await dispatch.content(w,vid)
        if response is None:raise HTTPException(404,'material.not_found')
        response.delete_cookie('obr_material_download',path=request.url.path)
        return response
    finally:await session.rollback()

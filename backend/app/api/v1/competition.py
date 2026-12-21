from base64 import b64encode
from app.models.competition_consent_revision import CompetitionConsentRevision
from app.schemas.competition import CompetitionConsentAccept, CompetitionConsentView, CompetitionConsentAcceptanceView
from app.services.competition_consent_rules import ACCEPTANCE_METHOD, validate_presentable_revision, validate_existing_acceptance, validate_acceptance_audit
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Header
from sqlalchemy import select, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm.exc import MultipleResultsFound
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.auth import get_current_user
from app.services.competition_intake import intake_open, load_intake_enabled
from app.db.session import get_db
from app.models.user import User
from app.models.competition import Competition, CompetitionApplication
from app.models.competition_audit import CompetitionApplicationEvent, CompetitionApplicationConsent
from app.schemas.competition import (
    CompetitionSubmitPost,
    CompetitionDraftPut,
    CompetitionApplicationView,
)
from app.services.competition_application_rules import (
    CompetitionValidationError,
    assert_can_submit,
    assert_can_edit_draft,
    normalize_draft_payload,
)


router = APIRouter(prefix="/competitions", tags=["competitions"])
SLUG = "distant-teacher"


async def _competition(session: AsyncSession, *, lock: bool = False):
    stmt = select(Competition).where(Competition.slug == SLUG)

    if lock:
        stmt = stmt.with_for_update()

    result = await session.execute(stmt)
    competition = result.scalar_one_or_none()

    if competition is None:
        raise HTTPException(
            status_code=404,
            detail="competition_not_configured",
        )

    return competition


async def _require_registration_open(session, competition: Competition):
    enabled = await load_intake_enabled(session, competition.id)
    now = (await session.execute(select(func.clock_timestamp()))).scalar_one()
    if not intake_open(enabled, competition.status, competition.applications_open_at,
                       competition.applications_close_at, now):
        raise HTTPException(status_code=409, detail="registration_closed")


async def _owned_application(
    session: AsyncSession,
    *,
    competition_id: str,
    user_id: str,
    lock: bool = False,
):
    stmt = select(CompetitionApplication).where(
        CompetitionApplication.competition_id == competition_id,
        CompetitionApplication.user_id == user_id,
    )

    if lock:
        stmt = stmt.with_for_update()

    result = await session.execute(stmt)
    return result.scalar_one_or_none()


def _view(application: CompetitionApplication) -> CompetitionApplicationView:
    return CompetitionApplicationView(
        id=str(application.id),
        status=application.status,
        version=application.version,
        position=application.position,
        organization_name=application.organization_name,
        municipality=application.municipality,
    )


@router.get(
    "/distant-teacher/my-application",
    response_model=CompetitionApplicationView | None,
)
async def get_my_application(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    return await _draft_operation(session, current_user.id)


async def _draft_operation(session, actor_id, payload=None, key=None):
    from app.services import competition_draft_writer_c42d as writer
    if not writer.WRITES_ENABLED:
        raise HTTPException(503, "competition_draft_not_enabled")
    # Auth dependencies may already have opened an implicit transaction.
    # This dedicated request session is rolled back on every failure.
    try:
        if payload is None:
            result = await writer.read_draft(session, actor_id=actor_id)
        else:
            result = await writer.save_draft(session, actor_id=actor_id,
                changes=payload.model_dump(exclude_unset=True, exclude={"expected_version"}),
                expected_version=payload.expected_version, idempotency_key=key)
        await session.commit()
        return result
    except CompetitionValidationError as exc:
        await session.rollback()
        status = (403 if any(x in exc.code for x in
            ("role_missing", "membership", "inactive", "unverified")) else
            404 if "competition_missing" in exc.code else
            422 if any(x in exc.code for x in ("invalid", "field", "length")) else 409)
        raise HTTPException(status, exc.code) from exc
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(409, "draft_conflict") from exc
    except Exception:
        await session.rollback()
        raise


@router.put(
    "/distant-teacher/my-application/draft",
    response_model=CompetitionApplicationView,
)
async def put_my_draft(
    payload: CompetitionDraftPut,
    idempotency_key: str = Header(..., alias="Idempotency-Key", min_length=16, max_length=128),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    return await _draft_operation(session, current_user.id, payload, idempotency_key)


def _approved_submission_consent():
    # No approved edition or trusted acceptance workflow is configured.
    # Deliberately not controlled by environment variables or request payload.
    return None


@router.post(
    "/distant-teacher/my-application/submit",
    response_model=CompetitionApplicationView,
)
async def submit_my_application(
    payload: CompetitionSubmitPost,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    try:
        approved = _approved_submission_consent()
        if approved is None:
            raise HTTPException(409, "submission_consent_not_configured")

        competition = await _competition(session, lock=True)
        await _require_registration_open(session, competition)
        application = await _owned_application(
            session, competition_id=competition.id,
            user_id=current_user.id, lock=True,
        )
        if (application is None or application.user_id != current_user.id
                or application.competition_id != competition.id):
            raise HTTPException(404, "application_not_found")
        if application.status != "draft":
            raise HTTPException(409, "application.invalid_submit_status")
        if application.version != payload.expected_version:
            raise HTTPException(409, "submission_version_conflict")

        # Only persisted acceptance matching the server-approved edition counts.
        result = await session.execute(
            select(CompetitionApplicationConsent).where(
                CompetitionApplicationConsent.application_id == application.id,
                CompetitionApplicationConsent.consent_version == approved[0],
                CompetitionApplicationConsent.consent_text_sha256 == approved[1],
            ).with_for_update()
        )
        consent = result.scalars().first()
        now = datetime.now(timezone.utc)
        verified = (
            consent is not None
            and consent.application_id == application.id
            and consent.consent_version == approved[0]
            and consent.consent_text_sha256 == approved[1]
            and consent.consented_at is not None
            and consent.consented_at.tzinfo is not None
            and consent.consented_at <= now
        )
        assert_can_submit(
            status=application.status, full_name=current_user.full_name,
            email=current_user.email, account_active=current_user.is_active,
            email_verified=current_user.is_email_verified,
            position=application.position,
            organization_name=application.organization_name,
            municipality=application.municipality,
            consent_verified=verified, registration_open=True,
        )
        # Recheck wall time after all lock waits, before any state change.
        await _require_registration_open(session, competition)
        application.status = "submitted"
        application.version += 1
        application.submitted_at = now
        session.add(CompetitionApplicationEvent(
            application_id=application.id, actor_user_id=current_user.id,
            event_type="application_submitted", previous_status="draft",
            new_status="submitted",
        ))
        await session.flush()
        view = _view(application)
        await session.commit()
        return view
    except CompetitionValidationError as exc:
        await session.rollback()
        raise HTTPException(409, exc.code) from exc
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(409, "submission_conflict") from exc
    except Exception:
        await session.rollback()
        raise


def _is_consent_revision_approved(revision):
    # Trusted administrative approval source is not implemented.
    # No request parameter, database flag or environment setting enables this.
    return False


async def _consent_revision(session, *, revision_id, lock=False):
    stmt = select(CompetitionConsentRevision).where(
        CompetitionConsentRevision.id == revision_id,
    ).execution_options(populate_existing=True)
    if lock:
        stmt = stmt.with_for_update()
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


def _validate_consent_revision(competition, revision):
    validate_presentable_revision(
        competition, revision, now=datetime.now(timezone.utc),
        approved=_is_consent_revision_approved(revision),
    )


def _acceptance_view(consent):
    return CompetitionConsentAcceptanceView(
        consent_id=consent.id, revision_id=consent.revision_id,
        consented_at=consent.consented_at,
    )


@router.get("/distant-teacher/consent", response_model=CompetitionConsentView)
async def get_competition_consent(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    try:
        if not current_user.is_active:
            raise HTTPException(403, "account_inactive")
        # A short shared transaction boundary prevents a torn pointer/revocation read.
        competition = await _competition(session, lock=True)
        revision = await _consent_revision(
            session, revision_id=competition.active_consent_revision_id, lock=True,
        )
        _validate_consent_revision(competition, revision)
        view = CompetitionConsentView(
            revision_id=revision.id, document_id=revision.document_id,
            version=revision.version, content_type=revision.content_type,
            content_base64=b64encode(revision.content).decode("ascii"),
            content_sha256=revision.content_sha256, effective_at=revision.effective_at,
        )
        await session.rollback()  # Read-only operation: release locks, no commit.
        return view
    except CompetitionValidationError as exc:
        await session.rollback()
        raise HTTPException(409, exc.code) from exc
    except Exception:
        await session.rollback()
        raise


@router.post(
    "/distant-teacher/my-application/consent",
    response_model=CompetitionConsentAcceptanceView,
)
async def accept_competition_consent(
    payload: CompetitionConsentAccept,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    try:
        if payload.accepted is not True:
            raise HTTPException(422, "consent.explicit_acceptance_required")
        if not current_user.is_active:
            raise HTTPException(403, "account_inactive")
        competition = await _competition(session, lock=True)
        application = await _owned_application(
            session, competition_id=competition.id, user_id=current_user.id, lock=True,
        )
        if (application is None or application.user_id != current_user.id
                or application.competition_id != competition.id):
            raise HTTPException(404, "application_not_found")
        if application.status != "draft":
            raise HTTPException(409, "application.not_editable")
        revision = await _consent_revision(
            session, revision_id=competition.active_consent_revision_id, lock=True,
        )
        # The submitted id is only a precondition; never a source of approval.
        _validate_consent_revision(competition, revision)
        if payload.revision_id != revision.id:
            raise HTTPException(409, "consent.revision_changed")
        result = await session.execute(
            select(CompetitionApplicationConsent).where(
                CompetitionApplicationConsent.application_id == application.id,
                CompetitionApplicationConsent.revision_id == revision.id,
            ).execution_options(populate_existing=True).with_for_update()
        )
        existing = result.scalar_one_or_none()
        # No validity result computed before the final awaited lock is reused.
        _validate_consent_revision(competition, revision)
        if payload.revision_id != revision.id:
            raise HTTPException(409, "consent.revision_changed")
        if existing is not None:
            validate_existing_acceptance(
                existing, application, revision, current_user, now=datetime.now(timezone.utc),
            )
            audit_result = await session.execute(
                select(CompetitionApplicationEvent).where(
                    CompetitionApplicationEvent.consent_id == existing.id,
                    CompetitionApplicationEvent.event_type == "consent_accepted",
                ).with_for_update()
            )
            try:
                audit_event = audit_result.scalar_one_or_none()
            except MultipleResultsFound as exc:
                raise CompetitionValidationError("consent.evidence_inconsistent") from exc
            validate_acceptance_audit(audit_event, existing)

        # Lock order: shared C fence -> competition -> application -> revision
        # -> acceptance -> existing audit (if any) -> user. User is locked last,
        # before any INSERT/flush, and held through commit/rollback. Ordinary
        # admin users UPDATE conflicts here; it never locks competition rows.
        # A scalar SELECT avoids reusing an identity-mapped authorization object.
        active_result = await session.execute(
            select(User.is_active).where(User.id == current_user.id).with_for_update()
        )
        if active_result.scalar_one_or_none() is not True:
            raise HTTPException(403, "account_inactive")
        _validate_consent_revision(competition, revision)
        now = datetime.now(timezone.utc)
        if existing is not None:
            view = _acceptance_view(existing)
        else:
            consent = CompetitionApplicationConsent(
                application_id=application.id, competition_id=competition.id,
                actor_user_id=current_user.id, revision_id=revision.id,
                consent_version=revision.version, consent_text_sha256=revision.content_sha256,
                acceptance_method=ACCEPTANCE_METHOD, consented_at=now,
            )
            session.add(consent)
            await session.flush()
            session.add(CompetitionApplicationEvent(
                application_id=application.id, actor_user_id=current_user.id,
                revision_id=revision.id, consent_id=consent.id,
                event_type="consent_accepted", created_at=now,
                previous_status="draft", new_status="draft",
            ))
            await session.flush()
            view = _acceptance_view(consent)
        await session.commit()
        return view
    except CompetitionValidationError as exc:
        await session.rollback()
        raise HTTPException(409, exc.code) from exc
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(409, "consent.concurrent_conflict") from exc
    except Exception:
        await session.rollback()
        raise

"""Only own entry status. Never imports the draft/consent/material routers."""
from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.auth import get_current_user
from app.services.competition_intake import load_intake_enabled
from app.db.session import get_db
from app.models.competition import Competition, CompetitionApplication
from app.models.user import User
from app.schemas.competition_entry import CompetitionEntryStatusView
from app.services.competition_entry_read_model import (
    CompetitionEntryFacts, assess_competition_entry,
)
from app.services.competition_membership_read_c41f import load_membership_entry_evidence
from app.services.competition_role_scope_c41e import (
    PARTICIPANT_ROLE, assess_competition_role_scope, load_global_competition_role_evidence,
)

router = APIRouter(prefix="/competitions/distant-teacher", tags=["competitions"])


@router.get("/entry-status", response_model=CompetitionEntryStatusView)
async def entry_status(
    response: Response,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    response.headers["Cache-Control"] = "no-store"
    # get_current_user also only SELECTs. Suppress ORM autoflush for all reads
    # here; no locks, mutations, flush, commit, receipts or event creation.
    with session.no_autoflush:
        competition = (await session.execute(select(Competition).where(
            Competition.slug == "distant-teacher",
        ))).scalar_one_or_none()
        now = (await session.execute(select(func.clock_timestamp()))).scalar_one()
        memberships, scope, admitted, application_status = [], None, False, None
        if competition is not None:
            try:
                membership = await load_membership_entry_evidence(
                    user=current_user, competition_id=competition.id,
                    session=session, evaluated_at=now,
                )
            except ValueError as exc:
                raise HTTPException(503, "competition.membership_evidence_invalid") from exc
            roles = await load_global_competition_role_evidence(user=current_user, session=session)
            scope = assess_competition_role_scope(
                global_roles=roles, competition_id=competition.id, membership=membership.proof,
            )
            admitted = PARTICIPANT_ROLE in scope.confirmed_role_codes
            memberships = [dict(role_code=role, state=state) for role, state in membership.states]
            application_status = (await session.execute(select(CompetitionApplication.status).where(
                CompetitionApplication.competition_id == competition.id,
                CompetitionApplication.user_id == current_user.id,
            ))).scalar_one_or_none()

        applications_enabled = await load_intake_enabled(session, competition.id) if competition else False

    decision = assess_competition_entry(CompetitionEntryFacts(
        authenticated=True,
        applications_enabled=applications_enabled,
        account_active=current_user.is_active,
        email_verified=current_user.is_email_verified,
        admission_verified=admitted,
        competition_status=competition.status if competition else None,
        applications_open_at=competition.applications_open_at if competition else None,
        applications_close_at=competition.applications_close_at if competition else None,
        evaluated_at=now,
        # An own status can be reported without opening the participant cabinet.
        owned_application_verified=admitted and application_status is not None,
        application_status=application_status if admitted else None,
    ))
    return CompetitionEntryStatusView(
        competition_exists=competition is not None,
        competition_status=competition.status if competition else None,
        timezone=competition.timezone if competition else None,
        applications_open_at=competition.applications_open_at if competition else None,
        applications_close_at=competition.applications_close_at if competition else None,
        evaluated_at=now,
        memberships=memberships,
        admission_verified=admitted,
        role_scope_state=scope.state if scope else None,
        application_status=application_status,
        ui={name: getattr(decision, name) for name in (
            "state", "reason", "registration_open", "can_view_own_application",
            "can_start_application", "can_update_draft", "can_upload_materials", "can_submit_application",
        )},
    )

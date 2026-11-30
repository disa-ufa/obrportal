"""Transactional draft repository. Unwired; caller owns a fresh transaction.

All membership/role administrators must lock Competition then User too.
Requires the reviewed membership and C42C receipt schemas before activation.
No engine, connection, environment feature flag, or automatic activation.
"""
from uuid import uuid4
from sqlalchemy import select, update, func
from app.models.user import User
from app.models.competition import Competition, CompetitionApplication as Application
from app.models.competition_audit import CompetitionApplicationEvent
from app.services.competition_application_rules import CompetitionValidationError
from app.services.competition_role_scope_c41e import load_global_competition_role_evidence
from app.services.competition_membership_read_c41f import load_verified_membership_proof
from app.services.competition_draft_guard_c42a import (
    DraftWriteFacts, OwnedDraftSnapshot, plan_draft_change,
)
from app.services.competition_draft_replay_c42c import (
    make_draft_request_identity, reservation_sql, scoped_receipt_lock_sql,
    adjudicate_saved_receipt, completion_sql, assert_plan_matches_request,
)

WRITES_ENABLED = False  # Deliberately source-only; not configurable from env/HTTP.


class LockedReader:
    def __init__(self, session):
        self.session = session

    async def execute(self, statement):
        return await self.session.execute(statement.with_for_update())


def snapshot(application):
    return {key: getattr(application, key) for key in (
        'id', 'competition_id', 'user_id', 'status', 'version',
        'position', 'organization_name', 'municipality',
    )}


async def load_context(session, actor_id):
    contest = (await session.execute(select(Competition).where(
        Competition.slug == 'distant-teacher').with_for_update()
        .execution_options(populate_existing=True))).scalar_one_or_none()
    if contest is None:
        raise CompetitionValidationError('draft.competition_missing')
    user = (await session.execute(select(User).where(User.id == actor_id)
        .with_for_update().execution_options(populate_existing=True))).scalar_one_or_none()
    if user is None:
        raise CompetitionValidationError('draft.account_inactive')
    now = (await session.execute(select(func.clock_timestamp()))).scalar_one()
    reader = LockedReader(session)
    roles = await load_global_competition_role_evidence(user=user, session=reader)
    membership = await load_verified_membership_proof(
        user=user, competition_id=contest.id, session=reader, evaluated_at=now)
    application = (await session.execute(select(Application).where(
        Application.competition_id == contest.id, Application.user_id == user.id
    ).with_for_update().execution_options(populate_existing=True))).scalar_one_or_none()
    facts = DraftWriteFacts(
        user_id=user.id, competition_id=contest.id, account_active=user.is_active,
        email_verified=user.is_email_verified, global_roles=roles, membership=membership,
        competition_status=contest.status, applications_open_at=contest.applications_open_at,
        applications_close_at=contest.applications_close_at, evaluated_at=now,
        owner_lookup_verified=True,
        existing=OwnedDraftSnapshot(application.id, contest.id, user.id,
            application.status, application.version) if application else None,
    )
    return facts, application


def check_access(facts):
    # Reuse C42A checks without binding replay to a stale application version.
    from dataclasses import replace
    plan_draft_change(facts=replace(facts, existing=None), changes={}, expected_version=None)


async def read_draft(session, *, actor_id):
    facts, application = await load_context(session, actor_id)
    # A participant may reopen a read-only application after registration closes.
    from app.services.competition_role_scope_c41e import assess_competition_role_scope, PARTICIPANT_ROLE
    scope = assess_competition_role_scope(global_roles=facts.global_roles,
        competition_id=facts.competition_id, membership=facts.membership)
    if PARTICIPANT_ROLE not in scope.confirmed_role_codes:
        raise CompetitionValidationError('draft.membership_not_verified')
    return snapshot(application) if application else None


async def save_draft(session, *, actor_id, changes, expected_version, idempotency_key):
    """Execute inside caller's transaction; never commit an intermediate state."""
    facts, application = await load_context(session, actor_id)
    check_access(facts)
    identity = make_draft_request_identity(competition_id=facts.competition_id,
        user_id=facts.user_id, changes=changes, expected_version=expected_version,
        idempotency_key=idempotency_key)
    receipt_id = (await session.execute(reservation_sql(identity),
        {'server_receipt_id': str(uuid4())})).scalar_one_or_none()
    if receipt_id is None:
        saved = (await session.execute(scoped_receipt_lock_sql(identity))).mappings().one()
        return adjudicate_saved_receipt(identity=identity, saved=saved)
    plan = plan_draft_change(facts=facts, changes=changes, expected_version=expected_version)
    assert_plan_matches_request(identity=identity, plan=plan, changes=changes,
        expected_version=expected_version)
    fields = dict(plan.normalized_fields)
    if plan.operation == 'create':
        application = Application(id=str(uuid4()), competition_id=facts.competition_id,
            user_id=facts.user_id, status='draft', version=1, **fields)
        session.add(application)
        await session.flush()
    else:
        application = (await session.execute(update(Application).where(
            Application.id == plan.application_id,
            Application.competition_id == facts.competition_id,
            Application.user_id == facts.user_id, Application.status == 'draft',
            Application.version == expected_version,
        ).values(**fields, version=Application.version + 1, updated_at=facts.evaluated_at)
            .returning(Application).execution_options(populate_existing=True))).scalar_one_or_none()
        if application is None:
            raise CompetitionValidationError('draft.version_conflict')
    event = CompetitionApplicationEvent(id=str(uuid4()), application_id=application.id,
        actor_user_id=facts.user_id,
        event_type='draft_created' if plan.operation == 'create' else 'draft_updated',
        previous_status=None if plan.operation == 'create' else 'draft', new_status='draft')
    session.add(event)
    await session.flush()
    response = snapshot(application)
    completed = (await session.execute(completion_sql(identity=identity, receipt_id=receipt_id,
        event_id=event.id, event_type=event.event_type, operation=plan.operation,
        response_snapshot=response))).scalar_one_or_none()
    if completed != receipt_id:
        raise CompetitionValidationError('draft.replay.incomplete')
    return response

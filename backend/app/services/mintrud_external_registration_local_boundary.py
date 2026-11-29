"""Local-only rollback boundary for external Mintrud registration.

Never expose this module as an HTTP route or a production writer.

Only the existing guarded local database and explicitly synthetic
protocol participants are permitted. No COMMIT operation is provided.
"""

import asyncio
from contextlib import asynccontextmanager
from re import fullmatch
from uuid import UUID


class ExternalRegistrationBoundaryError(ValueError):
    pass


LOCAL_HOST = "obr-m4p9-20261111-pg"
LOCAL_DATABASE = "obrportal_m4p9_workspace_20261111"
LOCAL_USERNAME = "obrportal_m4p9_login"

SYNTHETIC_COURSE_PREFIX = "sync6d-synthetic-"


def _require(condition, code):
    if not condition:
        raise ExternalRegistrationBoundaryError(code)


def _uuid(value):
    try:
        return (
            isinstance(value, str)
            and UUID(value).int != 0
            and str(UUID(value)) == value
        )
    except (ValueError, TypeError, AttributeError):
        return False


def validate_local_trial_target(*, settings, url):
    """Check configured target before opening a database connection."""

    _require(
        settings.environment == "local",
        "boundary.local_environment_required",
    )

    _require(
        settings.production_exports_enabled is False
        and settings.local_mintrud_xml_export_enabled is True,
        "boundary.local_release_gate_required",
    )

    _require(
        settings.local_mintrud_db_marker is not None,
        "boundary.local_marker_required",
    )

    _require(
        url.drivername == "postgresql+asyncpg"
        and url.host == LOCAL_HOST
        and url.port == 5432
        and url.database == LOCAL_DATABASE
        and url.username == LOCAL_USERNAME
        and not url.query,
        "boundary.local_database_required",
    )


def normalize_trial_scope(
    *,
    actor_id,
    protocol_id,
    obligation_ids,
    expected_snapshot_sha256,
):
    _require(
        _uuid(actor_id) and _uuid(protocol_id),
        "boundary.invalid_identity",
    )

    _require(
        isinstance(obligation_ids, (list, tuple))
        and 1 <= len(obligation_ids) <= 100
        and all(_uuid(value) for value in obligation_ids),
        "boundary.invalid_obligation_scope",
    )

    _require(
        len(set(obligation_ids)) == len(obligation_ids),
        "boundary.duplicate_obligation",
    )

    _require(
        isinstance(expected_snapshot_sha256, str)
        and fullmatch(
            r"[0-9a-f]{64}",
            expected_snapshot_sha256,
        ) is not None,
        "boundary.invalid_snapshot_hash",
    )

    return tuple(sorted(obligation_ids))


def validate_synthetic_membership(
    *,
    course_slug,
    rows,
    expected_ids,
):
    """Reject real courses, real learner emails and incomplete scope."""

    _require(
        isinstance(course_slug, str)
        and course_slug.startswith(SYNTHETIC_COURSE_PREFIX),
        "boundary.synthetic_course_required",
    )

    _require(
        isinstance(rows, (list, tuple))
        and len(rows) == len(expected_ids)
        and all(isinstance(row, dict) for row in rows),
        "boundary.protocol_member_count_mismatch",
    )

    for key in ("member_id", "enrollment_id", "obligation_id"):
        values = [row.get(key) for row in rows]

        _require(
            all(_uuid(value) for value in values)
            and len(set(values)) == len(rows),
            "boundary.invalid_member_" + key,
        )

    _require(
        {row["obligation_id"] for row in rows}
        == set(expected_ids),
        "boundary.incomplete_protocol_scope",
    )

    for row in rows:

        email = row.get("learner_email")

        _require(
            isinstance(email, str)
            and email.lower().endswith("@example.invalid"),
            "boundary.synthetic_learner_required",
        )

        _require(
            row.get("registry") == "mintrud"
            and row.get("enrollment_status") == "completed"
            and row.get("knowledge_check_result")
                == "satisfactory"
            and row.get("enrollment_id")
                == row.get("obligation_enrollment_id")
            and row.get("enrollment_course_id")
                == row.get("protocol_course_id"),
            "boundary.invalid_training_link",
        )

    return len(rows)


async def _query(session, sql, params=None):
    from sqlalchemy import text

    result = await session.execute(
        text(sql),
        params or {},
    )

    return [dict(row) for row in result.mappings().all()]


def _deny_commit(session):
    raise ExternalRegistrationBoundaryError(
        "boundary.commit_forbidden"
    )


@asynccontextmanager
async def open_local_trial_boundary(
    *,
    actor_id,
    protocol_id,
    obligation_ids,
    expected_snapshot_sha256,
):
    """Own one guarded local transaction and roll it back on exit."""

    from sqlalchemy import event, select, text
    from sqlalchemy.engine import make_url

    from app.core.config import settings
    from app.db.session import AsyncSessionLocal, engine

    from app.api.v1.rbac import get_user_permission_codes
    from app.models.user import User
    from app.models.role import Role, UserRole

    from app.services.registry_catalog_policy_fence import (
        begin_registry_catalog_policy_fence,
    )
    from app.services.registry_action_scope import (
        discover_registry_action_scope,
    )
    from app.services.registry_session_coordination import (
        RegistryCoordinatedSession,
    )
    from app.services.registry_release_gate import (
        require_mintrud_batch_exports_enabled,
    )

    ids = normalize_trial_scope(
        actor_id=actor_id,
        protocol_id=protocol_id,
        obligation_ids=obligation_ids,
        expected_snapshot_sha256=expected_snapshot_sha256,
    )

    validate_local_trial_target(
        settings=settings,
        url=make_url(settings.database_url),
    )

    validate_local_trial_target(
        settings=settings,
        url=engine.url,
    )

    _require(
        make_url(settings.database_url) == engine.url,
        "boundary.configured_engine_mismatch",
    )

    async with AsyncSessionLocal() as session:

        _require(
            session.bind is engine
            and isinstance(
                session.sync_session,
                RegistryCoordinatedSession,
            )
            and not session.in_transaction(),
            "boundary.coordinated_session_required",
        )

        event.listen(
            session.sync_session,
            "before_commit",
            _deny_commit,
        )

        try:
            fence = await asyncio.wait_for(
                begin_registry_catalog_policy_fence(
                    session=session,
                    mode="exclusive",
                ),
                timeout=10,
            )

            fence.require_session(session, "exclusive")

            await session.execute(text(
                "SET LOCAL lock_timeout = '3s'"
            ))

            await session.execute(text(
                "SET LOCAL statement_timeout = '15s'"
            ))

            # Verify the actual marker, database and restricted role.
            # This gate must not be bypassed or replaced by a mock.
            await require_mintrud_batch_exports_enabled(session)

            actor = await session.scalar(
                select(User).where(
                    User.id == actor_id,
                    User.is_active.is_(True),
                )
            )

            _require(
                actor is not None,
                "boundary.actor_not_found",
            )

            permissions = set(
                await get_user_permission_codes(actor, session)
            )

            _require(
                {"mintrud.approve", "mintrud.export"}
                .issubset(permissions),
                "boundary.permission_denied",
            )

            admin_role = await session.scalar(
                select(Role.id)
                .join(
                    UserRole,
                    UserRole.role_id == Role.id,
                )
                .where(
                    UserRole.user_id == actor_id,
                    UserRole.organization_id.is_(None),
                    Role.code == "admin",
                )
                .limit(1)
            )

            _require(
                admin_role is not None,
                "boundary.global_admin_required",
            )

            async with asyncio.timeout(45):

                before = await discover_registry_action_scope(
                    session=session,
                    actor_id=actor_id,
                    registry="mintrud",
                    obligation_ids=ids,
                )

                obligations = await fence.action_lockset(
                    source_fences=before.source_fences,
                    obligation_targets=before.targets,
                )

                after = await discover_registry_action_scope(
                    session=session,
                    actor_id=actor_id,
                    registry="mintrud",
                    obligation_ids=ids,
                )

                _require(
                    before == after
                    and len(obligations) == len(ids)
                    and {str(row.id) for row in obligations}
                        == set(ids),
                    "boundary.locked_scope_changed",
                )

                protocols = await _query(
                    session,
                    """
                    SELECT
                        p.id::text AS protocol_id,
                        p.course_id::text AS course_id,
                        p.status,
                        p.protocol_number,
                        p.protocol_date,
                        p.signed_at,
                        p.recorded_snapshot_sha256,
                        p.signed_source_sha256,
                        c.slug AS course_slug
                    FROM mintrud_knowledge_protocols p
                    JOIN courses c ON c.id = p.course_id
                    WHERE p.id::text = :pid
                    FOR UPDATE OF p
                    """,
                    {"pid": protocol_id},
                )

                _require(
                    len(protocols) == 1,
                    "boundary.protocol_not_found",
                )

                protocol = protocols[0]

                _require(
                    protocol["status"] == "recorded"
                    and protocol["signed_at"] is not None
                    and protocol["recorded_snapshot_sha256"]
                        == expected_snapshot_sha256
                    and protocol["signed_source_sha256"]
                        == expected_snapshot_sha256,
                    "boundary.signed_snapshot_mismatch",
                )

                members = await _query(
                    session,
                    """
                    SELECT
                        m.id::text AS member_id,
                        m.enrollment_id::text AS enrollment_id,
                        m.obligation_id::text AS obligation_id,
                        m.knowledge_check_result,
                        m.knowledge_check_date,

                        e.status AS enrollment_status,
                        e.course_id::text
                            AS enrollment_course_id,

                        p.course_id::text
                            AS protocol_course_id,

                        u.email AS learner_email,

                        o.registry,
                        o.enrollment_id::text
                            AS obligation_enrollment_id

                    FROM mintrud_knowledge_protocol_members m
                    JOIN mintrud_knowledge_protocols p
                        ON p.id = m.protocol_id
                    JOIN enrollments e
                        ON e.id = m.enrollment_id
                    JOIN users u
                        ON u.id = e.user_id
                    JOIN registry_obligations o
                        ON o.id = m.obligation_id

                    WHERE m.protocol_id::text = :pid
                    ORDER BY m.id
                    FOR UPDATE OF m
                    """,
                    {"pid": protocol_id},
                )

                count = await session.scalar(
                    text("""
                        SELECT COUNT(*)
                        FROM mintrud_knowledge_protocol_members
                        WHERE protocol_id::text = :pid
                    """),
                    {"pid": protocol_id},
                )

                _require(
                    count == len(members) == len(ids),
                    "boundary.incomplete_protocol_scope",
                )

                validate_synthetic_membership(
                    course_slug=protocol["course_slug"],
                    rows=members,
                    expected_ids=ids,
                )

                _require(
                    all(
                        row["knowledge_check_date"]
                            == protocol["protocol_date"]
                        for row in members
                    ),
                    "boundary.knowledge_date_mismatch",
                )

                fence.require_session(
                    session,
                    "exclusive",
                )

            # No mutation takes place here.
            # The future adapter will consume this transaction-local evidence.
            yield {
                "session": session,
                "fence": fence,
                "protocol": protocol,
                "members": members,
                "obligations": obligations,
                "actor_id": actor_id,
                "synthetic_only": True,
                "commit_authorized": False,
            }

        finally:

            try:
                if session.in_transaction():
                    await session.rollback()

                _require(
                    not session.in_transaction(),
                    "boundary.rollback_not_confirmed",
                )
            finally:
                event.remove(
                    session.sync_session,
                    "before_commit",
                    _deny_commit,
                )

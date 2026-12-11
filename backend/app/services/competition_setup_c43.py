"""Controlled competition bootstrap.

Not an HTTP endpoint or an authorization dependency.
Caller owns the transaction and must establish operator authority.
This service never opens registration or grants membership.
"""

from uuid import uuid4

from sqlalchemy import func, insert, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.models.audit_event import AuditEvent
from app.models.competition import Competition


SLUG = "distant-teacher"
TITLE = "Дистанционный учитель"
TIMEZONE = "Asia/Yekaterinburg"


class CompetitionSetupConflict(RuntimeError):
    pass


def initial_values():
    return {
        "slug": SLUG,
        "title": TITLE,
        "status": "draft",
        "timezone": TIMEZONE,
        "applications_open_at": None,
        "applications_close_at": None,
        "active_consent_revision_id": None,
    }


def build_create_statement(competition_id):
    table = Competition.__table__

    return (
        pg_insert(table)
        .values(
            id=competition_id,
            created_at=func.clock_timestamp(),
            updated_at=func.clock_timestamp(),
            **initial_values(),
        )
        .on_conflict_do_nothing(
            index_elements=[table.c.slug]
        )
        .returning(table.c.id)
    )


async def initialize_distant_teacher(session):
    """Create the draft and its audit event in the caller's transaction.

    Existing contests are never updated.
    The caller must commit or roll back the complete operation.
    """
    competition_id = str(uuid4())

    result = await session.execute(
        build_create_statement(competition_id)
    )

    created_id = result.scalar_one_or_none()

    if created_id is not None:
        await session.execute(
            insert(AuditEvent.__table__).values(
                id=str(uuid4()),
                created_at=func.clock_timestamp(),
                updated_at=func.clock_timestamp(),
                actor_user_id=None,
                action="competition.initialized",
                entity_type="competition",
                entity_id=created_id,
                payload={
                    "origin": "controlled_operator_bootstrap",
                    "slug": SLUG,
                    "status": "draft",
                    "registration_open": False,
                },
            )
        )

        return {
            "id": created_id,
            "created": True,
            **initial_values(),
        }

    table = Competition.__table__

    existing = (
        await session.execute(
            select(table)
            .where(table.c.slug == SLUG)
            .with_for_update()
        )
    ).mappings().one_or_none()

    if existing is None:
        raise CompetitionSetupConflict(
            "competition.bootstrap_conflict"
        )

    for key, expected in initial_values().items():
        if existing[key] != expected:
            raise CompetitionSetupConflict(
                "competition.existing_configuration_preserved"
            )

    return {
        "id": existing["id"],
        "created": False,
        **initial_values(),
    }

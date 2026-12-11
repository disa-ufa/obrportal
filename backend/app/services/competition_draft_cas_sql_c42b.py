"""C4.2B: compile-only SQLAlchemy Core plan for a FUTURE draft transaction.

NOT a writer: no session, engine, route, execute(), commit(), or permission grant.
C4.1F's membership table does not yet exist in the live database. A future
writer must perform fresh authenticated server-side checks, exact membership
and owner lookup with locks in the SAME transaction before using these DML
statements; check exactly one returned row and append the audit event before
COMMIT. Real PostgreSQL concurrency qualification and durable replay receipts
are not yet implemented.

The declarations below are unregistered SQLAlchemy Core tables for SQL
compilation only; they do not create/alter tables or register ORM metadata.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy import Integer, String, bindparam, column, insert, select, table, update

from app.services.competition_application_rules import (
    CompetitionValidationError,
    normalize_draft_payload,
)
from app.services.competition_draft_guard_c42a import DraftWritePlan


DRAFT_COLUMN_NAMES = ("position", "organization_name", "municipality")
_APPLICATIONS = table(
    "competition_applications",
    column("id", String()),
    column("competition_id", String()),
    column("user_id", String()),
    column("status", String(32)),
    column("version", Integer()),
    column("position", String(255)),
    column("organization_name", String(512)),
    column("municipality", String(255)),
)
_EVENTS = table(
    "competition_application_events",
    column("id", String()),
    column("application_id", String()),
    column("actor_user_id", String()),
    column("event_type", String(64)),
    column("previous_status", String(32)),
    column("new_status", String(32)),
)
_VIEW = tuple(_APPLICATIONS.c[x] for x in (
    "id", "competition_id", "user_id", "status", "version",
    *DRAFT_COLUMN_NAMES,
))

# These are negative capability declarations, not feature flags.
LIVE_WRITER_ENABLED = False
PERSISTENT_REPLAY_RECEIPTS_ENABLED = False
PG_CONCURRENCY_QUALIFIED = False


def _require(ok: bool, error: str) -> None:
    if not ok:
        raise CompetitionValidationError(error)


def _id(value: Any) -> bool:
    return (isinstance(value, str) and 0 < len(value) <= 128
            and value == value.strip() and all(ord(c) >= 32 for c in value))


def _checked_fields(plan: DraftWritePlan) -> dict[str, str | None]:
    _require(isinstance(plan.normalized_fields, tuple), "draft.sql.invalid_fields")
    fields: dict[str, str | None] = {}
    for entry in plan.normalized_fields:
        _require(isinstance(entry, tuple) and len(entry) == 2,
                 "draft.sql.invalid_fields")
        key, value = entry
        _require(isinstance(key, str) and key in DRAFT_COLUMN_NAMES
                 and key not in fields, "draft.sql.invalid_fields")
        fields[key] = value
    # Enforce canonical normalization, no client-controlled unknown columns.
    normalized = normalize_draft_payload(fields)
    _require(normalized == fields, "draft.sql.not_normalized")
    _require(tuple(sorted(fields.items())) == plan.normalized_fields,
             "draft.sql.not_canonical")
    return fields


@dataclass(frozen=True)
class DraftSqlBundle:
    """SQL templates only; cannot perform a mutation.

    The future transactional executor must abort if mutation RETURNING yields
    zero or multiple rows, then use the *actual* persisted id for read/audit.
    Never use an untrusted 'persisted_application_id'.
    """
    plan: DraftWritePlan
    mutation: Any
    read_after: Any
    event_type: str

    def audit_insert(self, *, persisted_application_id: str):
        """Build the event statement after one successful mutation RETURNING.

        Event id is an explicit server-generated bind value ``new_event_id``.
        Call ONLY inside the same transaction as mutation, before COMMIT.
        """
        _require(_id(persisted_application_id), "draft.sql.invalid_persisted_id")
        if self.plan.operation == "update":
            _require(persisted_application_id == self.plan.application_id,
                     "draft.sql.persisted_id_mismatch")
        return (
            insert(_EVENTS)
            .values(
                id=bindparam("new_event_id", type_=String()),
                application_id=persisted_application_id,
                actor_user_id=self.plan.user_id,
                event_type=self.event_type,
                previous_status=(None if self.plan.operation == "create" else "draft"),
                new_status="draft",
            )
            .returning(_EVENTS.c.id)
        )


def prepare_draft_cas_sql(plan: DraftWritePlan) -> DraftSqlBundle:
    """Compile deterministic create/CAS-update + scoped reload, never run.

    Input plan is a pure C4.2A projection, NOT proof of authorization.
    Exact checks must be repeated after locking rows within a future writer.
    """
    _require(isinstance(plan, DraftWritePlan), "draft.sql.invalid_plan")
    _require(_id(plan.competition_id) and _id(plan.user_id),
             "draft.sql.invalid_scope")
    fields = _checked_fields(plan)
    _require(plan.operation in ("create", "update"), "draft.sql.invalid_operation")
    if plan.operation == "create":
        _require(plan.application_id is None and plan.expected_version is None
                 and type(plan.projected_version) is int
                 and plan.projected_version == 1,
                 "draft.sql.invalid_create")
        # new_application_id MUST be generated by the future server executor.
        mutation = (
            insert(_APPLICATIONS)
            .values(
                id=bindparam("new_application_id", type_=String()),
                competition_id=plan.competition_id,
                user_id=plan.user_id,
                status="draft", version=1, **fields,
            )
            .returning(*_VIEW)
        )
        event_type = "draft_created"
    else:
        _require(_id(plan.application_id), "draft.sql.invalid_application_id")
        _require(type(plan.expected_version) is int and plan.expected_version >= 1,
                 "draft.sql.invalid_version")
        _require(type(plan.projected_version) is int
                 and plan.projected_version == plan.expected_version + 1,
                 "draft.sql.invalid_projected_version")
        _require(bool(fields), "draft.sql.empty_update")
        # True DB-level CAS: a stale expected_version returns 0 rows, not success.
        mutation = (
            update(_APPLICATIONS)
            .where(
                _APPLICATIONS.c.id == plan.application_id,
                _APPLICATIONS.c.competition_id == plan.competition_id,
                _APPLICATIONS.c.user_id == plan.user_id,
                _APPLICATIONS.c.status == "draft",
                _APPLICATIONS.c.version == plan.expected_version,
            )
            .values(version=_APPLICATIONS.c.version + 1, **fields)
            .returning(*_VIEW)
        )
        event_type = "draft_updated"
    # Use only server RETURNING id, not a caller-supplied application selector.
    read_after = (
        select(*_VIEW)
        .where(
            _APPLICATIONS.c.id == bindparam("persisted_application_id", type_=String()),
            _APPLICATIONS.c.competition_id == plan.competition_id,
            _APPLICATIONS.c.user_id == plan.user_id,
        )
    )
    return DraftSqlBundle(
        plan=plan, mutation=mutation, read_after=read_after,
        event_type=event_type,
    )

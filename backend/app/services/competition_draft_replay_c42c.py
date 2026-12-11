"""C4.2C SOURCE-ONLY: proposed durable draft replay receipts, never deployed.

The table below is isolated SQLAlchemy Core metadata with unresolved local
reference tables. Do not register it in application ORM/Alembic or create_all.
There is NO connection, session, execute, router, migration or write capability.

A future executor must, *inside a single PostgreSQL transaction*:
- lock contest/owner/membership and re-evaluate all trusted C4.2A facts;
- reserve an idempotency key before mutation and observe uniqueness;
- if reservation loses the race, lock the committed receipt, check fingerprint,
  and return exactly the original immutable snapshot for a matching request;
- otherwise run C4.2B CAS, require exactly one RETURNING row, append audit,
  finalize the receipt, and COMMIT all together; ROLLBACK on ANY failure.

Never persist a committed 'reserved' receipt. The database by itself cannot
prove this transactional ordering; real Postgres tests are a launch blocker.
Idempotency receipts do NOT substitute for authenticated user authorization.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import re
from typing import Any, Mapping

from sqlalchemy import (
    CheckConstraint, Column, DateTime, ForeignKey, ForeignKeyConstraint,
    Integer, MetaData, String, Table, UniqueConstraint, bindparam, func, select,
    update,
)
from sqlalchemy.dialects.postgresql import JSONB, insert as pg_insert

from app.services.competition_application_rules import CompetitionValidationError, normalize_draft_payload
from app.services.competition_draft_cas_sql_c42b import prepare_draft_cas_sql
from app.services.competition_draft_guard_c42a import DraftWritePlan


# Reference placeholders are only for offline DDL compilation.
_receipt_metadata = MetaData()
_users = Table("users", _receipt_metadata, Column("id", String(), primary_key=True))
_competitions = Table("competitions", _receipt_metadata, Column("id", String(), primary_key=True))
_applications = Table(
    "competition_applications", _receipt_metadata,
    Column("id", String(), primary_key=True),
    Column("user_id", String(), nullable=False),
    Column("competition_id", String(), nullable=False),
    UniqueConstraint("id", "user_id", "competition_id", name="uq_ca_owner_competition"),
)
_events = Table(
    "competition_application_events", _receipt_metadata,
    Column("id", String(), primary_key=True),
    Column("application_id", String(), nullable=False),
    Column("event_type", String(64), nullable=False),
    UniqueConstraint("id", "application_id", "event_type", name="uq_cae_submission_identity"),
)

# CONCEPTUAL SCHEMA ONLY: do not call metadata.create_all or attach to Base.
draft_receipts = Table(
    "competition_draft_request_receipts", _receipt_metadata,
    Column("id", String(), primary_key=True),
    Column("competition_id", String(), ForeignKey("competitions.id", ondelete="RESTRICT"), nullable=False),
    Column("user_id", String(), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
    Column("key_sha256", String(64), nullable=False),
    Column("request_sha256", String(64), nullable=False),
    Column("state", String(16), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("completed_at", DateTime(timezone=True)),
    Column("application_id", String()),
    Column("event_id", String()),
    Column("event_type", String(64)),
    Column("application_version", Integer()),
    Column("response_snapshot", JSONB()),
    UniqueConstraint("competition_id", "user_id", "key_sha256", name="uq_cdr_contest_user_key"),
    ForeignKeyConstraint(
        ["application_id", "user_id", "competition_id"],
        ["competition_applications.id", "competition_applications.user_id", "competition_applications.competition_id"],
        ondelete="RESTRICT", name="fk_cdr_exact_owner",
    ),
    ForeignKeyConstraint(
        ["event_id", "application_id", "event_type"],
        ["competition_application_events.id", "competition_application_events.application_id", "competition_application_events.event_type"],
        ondelete="RESTRICT", name="fk_cdr_audit_event",
    ),
    CheckConstraint("key_sha256 ~ '^[a-f0-9]{64}$'", name="ck_cdr_key_digest"),
    CheckConstraint("request_sha256 ~ '^[a-f0-9]{64}$'", name="ck_cdr_request_digest"),
    CheckConstraint("state IN ('reserved', 'completed')", name="ck_cdr_state"),
    CheckConstraint("event_type IS NULL OR event_type IN ('draft_created', 'draft_updated')", name="ck_cdr_event_type"),
    CheckConstraint("application_version IS NULL OR application_version >= 1", name="ck_cdr_version"),
    CheckConstraint("(state = 'reserved' AND completed_at IS NULL AND application_id IS NULL AND event_id IS NULL AND event_type IS NULL AND application_version IS NULL AND response_snapshot IS NULL) OR (state = 'completed' AND completed_at IS NOT NULL AND application_id IS NOT NULL AND event_id IS NOT NULL AND event_type IS NOT NULL AND application_version IS NOT NULL AND response_snapshot IS NOT NULL)", name="ck_cdr_evidence"),
)

# Negative capability declarations; these MUST NOT become feature switches.
SCHEMA_DEPLOYED = False
EXECUTOR_ENABLED = False
POSTGRESQL_CONCURRENCY_QUALIFIED = False

_KEY = re.compile(r"[A-Za-z0-9_-]{16,128}\Z", re.ASCII)
_DIGEST = re.compile(r"[0-9a-f]{64}\Z", re.ASCII)


def _require(ok: bool, code: str) -> None:
    if not ok:
        raise CompetitionValidationError(code)


def _ident(value: Any) -> bool:
    return isinstance(value, str) and 0 < len(value) <= 128 and value == value.strip() and all(ord(c) >= 32 for c in value)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@dataclass(frozen=True)
class DraftRequestIdentity:
    competition_id: str
    user_id: str
    key_sha256: str
    request_sha256: str


def _fingerprint_request(*, competition_id: str, user_id: str,
                         changes: Mapping[str, Any], expected_version: int | None) -> str:
    _require(_ident(competition_id) and _ident(user_id), "draft.replay.invalid_scope")
    _require(expected_version is None or (type(expected_version) is int and expected_version >= 1),
             "draft.replay.invalid_version")
    # Only allow the existing C3.2 public draft fields and normalize exactly
    # as the API. This computation must be independent of current DB state.
    normalized = normalize_draft_payload(changes)
    canonical = {
        "contract": "obrportal-draft-c42c-v1",
        "competition_id": competition_id, "user_id": user_id,
        "expected_version": expected_version,
        "fields": sorted(normalized.items()),
    }
    return _sha(json.dumps(canonical, ensure_ascii=False, sort_keys=True,
                           separators=(",", ":")).encode("utf-8"))


def make_draft_request_identity(*, competition_id: str, user_id: str,
                                changes: Mapping[str, Any],
                                expected_version: int | None,
                                idempotency_key: str) -> DraftRequestIdentity:
    """Fingerprint incoming request BEFORE loading existing application state.

    The actor and contest IDs must come from trusted backend identity/lookup,
    NOT the request body. The same request has the same fingerprint even if the
    application has since been saved/updated. Never use this as authorization.
    """
    _require(type(idempotency_key) is str and _KEY.fullmatch(idempotency_key) is not None,
             "draft.replay.invalid_key")
    return DraftRequestIdentity(
        competition_id=competition_id, user_id=user_id,
        key_sha256=_sha(b"obrportal-c42c-key-v1\0" + idempotency_key.encode("ascii")),
        request_sha256=_fingerprint_request(
            competition_id=competition_id, user_id=user_id,
            changes=changes, expected_version=expected_version,
        ),
    )


def assert_plan_matches_request(*, identity: DraftRequestIdentity, plan: DraftWritePlan,
                                changes: Mapping[str, Any], expected_version: int | None) -> None:
    """Link freshly verified C4.2A plan to the ORIGINAL incoming request.

    Use only AFTER a receipt reservation on a NEW request; replay checks do not
    need a plan (and must work when the original application state has changed).
    """
    _check(identity)
    prepare_draft_cas_sql(plan)
    _require(plan.user_id == identity.user_id and plan.competition_id == identity.competition_id
             and plan.expected_version == expected_version
             and plan.normalized_fields == tuple(sorted(normalize_draft_payload(changes).items()))
             and identity.request_sha256 == _fingerprint_request(
                 competition_id=identity.competition_id, user_id=identity.user_id,
                 changes=changes, expected_version=expected_version),
             "draft.replay.plan_mismatch")


def _check(identity: DraftRequestIdentity) -> None:
    _require(isinstance(identity, DraftRequestIdentity)
             and _ident(identity.competition_id) and _ident(identity.user_id)
             and type(identity.key_sha256) is str and _DIGEST.fullmatch(identity.key_sha256) is not None
             and type(identity.request_sha256) is str and _DIGEST.fullmatch(identity.request_sha256) is not None,
             "draft.replay.invalid_identity")


def reservation_sql(identity: DraftRequestIdentity):
    """Unique insert; 0 RETURNING rows means lookup existing receipt under lock.

    Pending receipt must be finalized in same transaction; never COMMIT pending.
    """
    _check(identity)
    stmt = pg_insert(draft_receipts).values(
        id=bindparam("server_receipt_id", type_=String()),
        competition_id=identity.competition_id,
        user_id=identity.user_id,
        key_sha256=identity.key_sha256,
        request_sha256=identity.request_sha256,
        state="reserved", created_at=func.now(),
    )
    return stmt.on_conflict_do_nothing(
        constraint="uq_cdr_contest_user_key",
    ).returning(draft_receipts.c.id)


def scoped_receipt_lock_sql(identity: DraftRequestIdentity):
    _check(identity)
    return (
        select(draft_receipts)
        .where(
            draft_receipts.c.competition_id == identity.competition_id,
            draft_receipts.c.user_id == identity.user_id,
            draft_receipts.c.key_sha256 == identity.key_sha256,
        )
        .with_for_update()
    )


def _snapshot(value: Mapping[str, Any], *, identity: DraftRequestIdentity) -> dict[str, Any]:
    _require(isinstance(value, Mapping) and set(value.keys()) == {
        "id", "competition_id", "user_id", "status", "version",
        "position", "organization_name", "municipality",
    }, "draft.replay.invalid_snapshot")
    _require(_ident(value["id"])
             and value["competition_id"] == identity.competition_id
             and value["user_id"] == identity.user_id
             and value["status"] == "draft"
             and type(value["version"]) is int and value["version"] >= 1,
             "draft.replay.invalid_snapshot")
    for k in ("position", "organization_name", "municipality"):
        _require(value[k] is None or isinstance(value[k], str),
                 "draft.replay.invalid_snapshot")
    return dict(value)


def completion_sql(*, identity: DraftRequestIdentity, receipt_id: str,
                   event_id: str, event_type: str, operation: str,
                   response_snapshot: Mapping[str, Any]):
    """Finalize a RESERVED receipt only after exact mutation/audit RETURNING.

    Caller must validate the actual returned application and event IDs.
    Caller must execute in same DB transaction, require one RETURNING row.
    """
    _check(identity)
    _require(_ident(receipt_id) and _ident(event_id), "draft.replay.invalid_result_id")
    _require(operation in ("create", "update") and event_type == ("draft_created" if operation == "create" else "draft_updated"), "draft.replay.invalid_event_type")
    snap = _snapshot(response_snapshot, identity=identity)
    return (
        update(draft_receipts)
        .where(
            draft_receipts.c.id == receipt_id,
            draft_receipts.c.competition_id == identity.competition_id,
            draft_receipts.c.user_id == identity.user_id,
            draft_receipts.c.key_sha256 == identity.key_sha256,
            draft_receipts.c.request_sha256 == identity.request_sha256,
            draft_receipts.c.state == "reserved",
        )
        .values(
            state="completed", completed_at=func.now(),
            application_id=snap["id"], event_id=event_id, event_type=event_type,
            application_version=snap["version"], response_snapshot=snap,
        )
        .returning(draft_receipts.c.id)
    )


def adjudicate_saved_receipt(*, identity: DraftRequestIdentity,
                              saved: Mapping[str, Any]) -> dict[str, Any]:
    """Return saved immutable response or fail closed.

    A different payload under the same key is a conflict, never replay.
    DB rows are still re-scoped and validated before returning any PII.
    """
    _check(identity)
    _require(isinstance(saved, Mapping), "draft.replay.invalid_saved_receipt")
    for field, value in (
        ("competition_id", identity.competition_id),
        ("user_id", identity.user_id),
        ("key_sha256", identity.key_sha256),
    ):
        _require(saved.get(field) == value, "draft.replay.scope_mismatch")
    _require(saved.get("request_sha256") == identity.request_sha256,
             "draft.replay.key_conflict")
    _require(saved.get("state") == "completed", "draft.replay.incomplete")
    _require(_ident(saved.get("id")) and _ident(saved.get("event_id"))
             and saved.get("event_type") in ("draft_created", "draft_updated"),
             "draft.replay.invalid_saved_receipt")
    snapshot = _snapshot(saved.get("response_snapshot"), identity=identity)
    _require(saved.get("application_id") == snapshot["id"]
             and type(saved.get("application_version")) is int
             and saved["application_version"] == snapshot["version"],
             "draft.replay.invalid_saved_receipt")
    t = saved.get("completed_at")
    _require(isinstance(t, datetime) and t.tzinfo is not None
             and t.utcoffset() is not None,
             "draft.replay.invalid_saved_receipt")
    return snapshot

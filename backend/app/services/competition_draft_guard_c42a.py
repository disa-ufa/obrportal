"""C4.2A source-only draft mutation precondition planner.

This module MUST NOT be used as an authorization dependency or as a writer.
It has no route, DB session, mutation, or persistent receipt implementation.
Facts supplied here are intended to be independently loaded from trusted
server-side queries inside the *same future write transaction*, under locks.
Passing caller-supplied booleans, JWT claims, or frontend roles is unsafe.

C3.2 already has the live-source draft GET/PUT code (currently unregistered),
owner+competition uniqueness, and optimistic version checks. This planner
makes future transaction preconditions explicit without duplicating that API.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Mapping

from app.services.competition_application_rules import (
    CompetitionValidationError,
    normalize_draft_payload,
)
from app.services.competition_role_scope_c41e import (
    GlobalRoleEvidence,
    MembershipProof,
    PARTICIPANT_ROLE,
)


@dataclass(frozen=True)
class OwnedDraftSnapshot:
    # This MUST come from a locked exact (competition_id,user_id) SELECT.
    application_id: str
    competition_id: str
    user_id: str
    status: str
    version: int


@dataclass(frozen=True)
class DraftWriteFacts:
    # Populate only from backend identity, locked DB rows and aware DB clock.
    user_id: str
    competition_id: str
    account_active: bool
    email_verified: bool
    global_roles: GlobalRoleEvidence | None
    membership: MembershipProof | None
    competition_status: str
    applications_open_at: datetime | None
    applications_close_at: datetime | None
    evaluated_at: datetime
    # True only after *server-side* locked owner-scoped lookup, including a
    # trusted negative lookup for creation. Never accept this from a client.
    owner_lookup_verified: bool
    existing: OwnedDraftSnapshot | None = None


@dataclass(frozen=True)
class DraftWritePlan:
    """Pure projected command; is NOT proof of write permission."""
    operation: str  # create|update
    competition_id: str
    user_id: str
    application_id: str | None
    expected_version: int | None
    projected_version: int
    normalized_fields: tuple[tuple[str, str | None], ...]


def _id(value: Any) -> bool:
    return (
        isinstance(value, str)
        and 0 < len(value) <= 128
        and value == value.strip()
        and all(ord(c) >= 32 for c in value)
    )


def _aware(value: Any) -> bool:
    return (
        isinstance(value, datetime)
        and value.tzinfo is not None
        and value.utcoffset() is not None
    )


def _require(condition: bool, code: str) -> None:
    if not condition:
        raise CompetitionValidationError(code)


def plan_draft_change(
    *, facts: DraftWriteFacts, changes: Mapping[str, Any],
    expected_version: int | None,
) -> DraftWritePlan:
    """Compute a fail-closed plan with no side effects or grant authority.

    The future writer must re-read and recheck ALL these facts in the same
    locked transaction immediately before mutation; it must enforce database
    unique constraints and CAS and commit an audit event atomically.
    """
    _require(isinstance(facts, DraftWriteFacts), "draft.invalid_facts")
    _require(_id(facts.user_id) and _id(facts.competition_id), "draft.invalid_scope")
    _require(facts.account_active is True, "draft.account_inactive")
    _require(facts.email_verified is True, "draft.email_unverified")
    _require(
        isinstance(facts.global_roles, GlobalRoleEvidence)
        and facts.global_roles.user_id == facts.user_id
        and facts.global_roles.account_active is True
        and facts.global_roles.email_verified is True
        and PARTICIPANT_ROLE in facts.global_roles.global_competition_roles,
        "draft.participant_role_missing",
    )
    _require(
        isinstance(facts.membership, MembershipProof)
        and facts.membership.verified is True
        and facts.membership.user_id == facts.user_id
        and facts.membership.competition_id == facts.competition_id
        and PARTICIPANT_ROLE in facts.membership.verified_role_codes,
        "draft.membership_not_verified",
    )
    _require(
        _aware(facts.applications_open_at)
        and _aware(facts.applications_close_at)
        and _aware(facts.evaluated_at)
        and facts.applications_open_at < facts.applications_close_at,
        "draft.invalid_registration_window",
    )
    _require(
        facts.competition_status == "registration"
        and facts.applications_open_at.astimezone(timezone.utc)
        <= facts.evaluated_at.astimezone(timezone.utc)
        < facts.applications_close_at.astimezone(timezone.utc),
        "draft.registration_closed",
    )
    _require(facts.owner_lookup_verified is True, "draft.ownership_unverified")
    _require(
        expected_version is None
        or (type(expected_version) is int and expected_version >= 1),
        "draft.invalid_expected_version",
    )
    # Reuse existing C3.2 allowlist and normalization; do not invent a second
    # request schema or allow client-supplied owners, statuses, or versions.
    normalized = normalize_draft_payload(changes)
    existing = facts.existing
    if existing is None:
        _require(expected_version is None, "draft.version_conflict")
        return DraftWritePlan(
            operation="create", competition_id=facts.competition_id,
            user_id=facts.user_id, application_id=None,
            expected_version=None, projected_version=1,
            normalized_fields=tuple(sorted(normalized.items())),
        )
    _require(isinstance(existing, OwnedDraftSnapshot), "draft.invalid_snapshot")
    _require(
        _id(existing.application_id)
        and existing.user_id == facts.user_id
        and existing.competition_id == facts.competition_id,
        "draft.ownership_mismatch",
    )
    _require(existing.status == "draft", "application.not_editable")
    _require(
        type(existing.version) is int and existing.version >= 1,
        "draft.invalid_stored_version",
    )
    _require(expected_version == existing.version, "draft.version_conflict")
    _require(bool(normalized), "draft.empty_update")
    return DraftWritePlan(
        operation="update", competition_id=facts.competition_id,
        user_id=facts.user_id, application_id=existing.application_id,
        expected_version=existing.version, projected_version=existing.version + 1,
        normalized_fields=tuple(sorted(normalized.items())),
    )

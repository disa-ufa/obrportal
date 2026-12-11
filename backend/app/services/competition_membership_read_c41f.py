"""Fail-closed SELECT readers for contest-scoped membership.

Requires the existing 20261123_membership_c42f schema; never installs it.
ENTRY-R1 adds a status projection, without membership creation or writes.

A role assignment alone is not membership. This reader produces MembershipProof
only from a server-side exact user+contest lookup of approved rows with separate
reviewer, aware approval timestamp, and no revocation. A future migration and
review workflow must implement/enforce this schema and record provenance.
"""
from __future__ import annotations

from datetime import datetime, timezone
from dataclasses import dataclass
from typing import Any

from sqlalchemy import DateTime, String, column, select, table
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.competition_role_scope_c41e import (
    COMPETITION_ROLE_CODES,
    MembershipProof,
)


# SQLAlchemy Core declaration for compiling/testing the FUTURE read contract.
# It is deliberately not registered with the application's ORM metadata.
# It never creates a table and does not run DDL.
_memberships = table(
    "competition_memberships",
    column("competition_id", String()),
    column("user_id", String()),
    column("role_code", String(64)),
    column("state", String(32)),
    column("verified_by_user_id", String()),
    column("verified_at", DateTime(timezone=True)),
    column("revoked_at", DateTime(timezone=True)),
)


def _id(value: Any) -> bool:
    return (isinstance(value, str) and 0 < len(value) <= 128
            and value == value.strip() and all(ord(c) >= 32 for c in value))


def _aware(value: Any) -> bool:
    return (isinstance(value, datetime) and value.tzinfo is not None
            and value.utcoffset() is not None)


def competition_memberships_query(
    *, user_id: str, competition_id: str, include_unapproved: bool = False,
):
    """Exact contest/user SELECT; approved-only unless reading entry status."""
    query = (
        select(
            _memberships.c.competition_id,
            _memberships.c.user_id,
            _memberships.c.role_code,
            _memberships.c.state,
            _memberships.c.verified_by_user_id,
            _memberships.c.verified_at,
            _memberships.c.revoked_at,
        )
        .where(
            _memberships.c.user_id == user_id,
            _memberships.c.competition_id == competition_id,
        )
        .order_by(_memberships.c.role_code)
    )
    if not include_unapproved:
        query = query.where(_memberships.c.state == "approved")
    return query


async def load_verified_membership_proof(
    *, user: Any, competition_id: str, session: AsyncSession,
    evaluated_at: datetime | None = None,
) -> MembershipProof | None:
    """Read only; caller must provide the reviewed membership schema.

    ``user`` must be an identity obtained by the backend's get_current_user,
    ``competition_id`` a competition selected through trusted server lookup.
    The passed session is never committed or flushed. Its query requires a
    future, separately approved schema. Returning a proof is UI-read-only
    evidence: every actual mutation must recheck access transactionally.
    """
    if user is None:
        return None
    user_id = getattr(user, "id", None)
    if not _id(user_id) or not _id(competition_id):
        return None
    if getattr(user, "is_active", None) is not True:
        return None
    if getattr(user, "is_email_verified", None) is not True:
        return None
    now = evaluated_at if evaluated_at is not None else datetime.now(timezone.utc)
    if not _aware(now):
        return None

    result = await session.execute(
        competition_memberships_query(user_id=user_id, competition_id=competition_id)
    )
    rows = result.all()
    return _proof_from_rows(rows, user_id=user_id, competition_id=competition_id, now=now)


def _proof_from_rows(rows, *, user_id: str, competition_id: str, now: datetime):
    if not rows:
        return None
    roles = set()
    for row in rows:
        # Fixed column order is intentional; no user-controlled field mappings.
        if len(row) != 7:
            return None
        cid, uid, code, state, verifier_id, verified_at, revoked_at = row
        if (cid != competition_id or uid != user_id
                or code not in COMPETITION_ROLE_CODES or code in roles
                or state != "approved" or not _id(verifier_id)
                or verifier_id == user_id or not _aware(verified_at)
                or verified_at.astimezone(timezone.utc) > now.astimezone(timezone.utc)
                or revoked_at is not None):
            return None
        roles.add(code)
    if not roles:
        return None
    return MembershipProof(
        user_id=user_id,
        competition_id=competition_id,
        verified_role_codes=frozenset(roles),
        verified=True,
    )


@dataclass(frozen=True)
class MembershipEntryEvidence:
    # Existing DB states; an empty tuple means no membership in this contest.
    states: tuple[tuple[str, str], ...]
    proof: MembershipProof | None


async def load_membership_entry_evidence(
    *, user: Any, competition_id: str, session: AsyncSession, evaluated_at: datetime,
) -> MembershipEntryEvidence:
    """One SELECT snapshot for all own states and the existing proof validator.

    No IDs or approval provenance leave this reader. Invalid scope/state fails
    closed rather than reflecting another participant's row.
    """
    user_id = getattr(user, "id", None)
    if not _id(user_id) or not _id(competition_id) or not _aware(evaluated_at):
        raise ValueError("competition.membership_evidence_invalid")
    rows = (await session.execute(competition_memberships_query(
        user_id=user_id, competition_id=competition_id, include_unapproved=True,
    ))).all()
    states = {}
    for row in rows:
        if len(row) != 7:
            raise ValueError("competition.membership_evidence_invalid")
        cid, uid, role, state, *_ = row
        if (cid != competition_id or uid != user_id or role not in COMPETITION_ROLE_CODES
                or role in states or state not in {"pending", "approved", "rejected", "revoked"}):
            raise ValueError("competition.membership_evidence_invalid")
        states[role] = state
    proof = None
    if (getattr(user, "is_active", None) is True
            and getattr(user, "is_email_verified", None) is True):
        proof = _proof_from_rows(
            [row for row in rows if row[3] == "approved"],
            user_id=user_id, competition_id=competition_id, now=evaluated_at,
        )
    return MembershipEntryEvidence(tuple(sorted(states.items())), proof)

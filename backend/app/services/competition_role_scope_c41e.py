"""C4.1E - read-only competition role and contest-scope evidence.

Source-only. No HTTP endpoint, role creation, permission granting or DB writes.

IMPORTANT: This module is not an authorization dependency. A future caller must
obtain MembershipProof from an independently verified, user-and-contest-scoped
server-side record. URL parameters, frontend roles and a JWT claim must NEVER
be used as proof. All actual write authorization must be checked on the server
in the same transaction as a write.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.role import Role, UserRole


# Proposed role codes, aligned with the existing competition_expert frontend
# marker. No roles or permissions are created by this module.
PARTICIPANT_ROLE = "competition_participant"
EXPERT_ROLE = "competition_expert"
COMMITTEE_ROLE = "competition_committee"
COMPETITION_ROLE_CODES = frozenset({PARTICIPANT_ROLE, EXPERT_ROLE, COMMITTEE_ROLE})


@dataclass(frozen=True)
class GlobalRoleEvidence:
    """Obtained ONLY by querying the user's GLOBAL role assignments."""

    user_id: str
    account_active: bool
    email_verified: bool
    global_competition_roles: frozenset[str]


@dataclass(frozen=True)
class MembershipProof:
    """Shape for FUTURE independently verified, contest-scoped evidence.

    No implementation of a trusted membership loader is provided in C4.1E;
    therefore normal use must supply None and remain fail-closed.
    """

    user_id: str
    competition_id: str
    verified_role_codes: frozenset[str]
    verified: bool


@dataclass(frozen=True)
class RoleScopeProjection:
    state: str
    reason: str
    # Role hints are never authorization or proof of participation.
    confirmed_role_codes: tuple[str, ...] = ()
    can_create_application: bool = False
    can_update_application: bool = False
    can_upload_materials: bool = False
    can_submit_application: bool = False
    can_assess_submission: bool = False
    can_manage_competition: bool = False


def global_competition_roles_query(user_id: Any):
    """Bound, strictly global, exact-code query; read-only SELECT."""
    return (
        select(Role.code)
        .join(UserRole, UserRole.role_id == Role.id)
        .where(
            UserRole.user_id == user_id,
            UserRole.organization_id.is_(None),
            Role.code.in_(tuple(sorted(COMPETITION_ROLE_CODES))),
        )
        .order_by(Role.code)
    )


async def load_global_competition_role_evidence(
    *, user: Any, session: AsyncSession,
) -> GlobalRoleEvidence:
    """Read roles for a user already validated by get_current_user.

    Reject inactive/unverified users before querying. Unscoped learner,
    teacher, portal-admin and organization-scoped assignments do not confer
    competition roles. Does not query or mutate competition memberships.
    """
    if user is None:
        return GlobalRoleEvidence("", False, False, frozenset())
    uid = str(getattr(user, "id", "") or "")
    active = getattr(user, "is_active", None) is True
    verified = getattr(user, "is_email_verified", None) is True
    if not uid or not active or not verified:
        return GlobalRoleEvidence(uid, active, verified, frozenset())
    result = await session.execute(global_competition_roles_query(user.id))
    role_codes = frozenset(
        row[0] for row in result.all()
        if isinstance(row[0], str) and row[0] in COMPETITION_ROLE_CODES
    )
    return GlobalRoleEvidence(uid, active, verified, role_codes)


def assess_competition_role_scope(
    *,
    global_roles: GlobalRoleEvidence,
    competition_id: str,
    membership: MembershipProof | None = None,
) -> RoleScopeProjection:
    """Safe UI/read-only projection, NEVER permission to write.

    Since no trusted membership resolver exists in this stage, callers should
    pass membership=None. Role + contest-specific proof are both required for
    even a read-only confirmation of a competition role.
    """
    if not isinstance(global_roles, GlobalRoleEvidence):
        return RoleScopeProjection("invalid_evidence", "competition.role_evidence_invalid")
    if not global_roles.user_id or global_roles.account_active is not True:
        return RoleScopeProjection("not_authenticated", "auth.inactive_or_missing")
    if global_roles.email_verified is not True:
        return RoleScopeProjection("email_verification_required", "auth.email_unverified")
    if not isinstance(competition_id, str) or not competition_id.strip():
        return RoleScopeProjection("competition_scope_missing", "competition.id_missing")
    roles = global_roles.global_competition_roles & COMPETITION_ROLE_CODES
    if not roles:
        return RoleScopeProjection("no_competition_role", "competition.role_not_assigned")
    if (
        not isinstance(membership, MembershipProof)
        or membership.verified is not True
        or membership.user_id != global_roles.user_id
        or membership.competition_id != competition_id
    ):
        return RoleScopeProjection("membership_unverified", "competition.membership_not_verified")
    eligible = roles & membership.verified_role_codes & COMPETITION_ROLE_CODES
    if not eligible:
        return RoleScopeProjection("role_scope_mismatch", "competition.role_scope_mismatch")
    return RoleScopeProjection(
        "roles_confirmed_read_only", "competition.backend_not_qualified",
        confirmed_role_codes=tuple(sorted(eligible)),
    )

"""C4.1D: fail-closed, read-only competition entry projection.

This is NOT an authorization dependency, not a database adapter and not a
permission grant. All inputs must be obtained server-side from verified
session/ownership/admission queries once those integrations are qualified.
No HTTP routes, database operations or feature toggles are defined here.
"""

from dataclasses import dataclass
from datetime import datetime, timezone


KNOWN_APPLICATION_STATES = frozenset({
    "draft", "submitted", "under_review", "correction_requested",
    "admitted", "rejected", "withdrawn",
})


@dataclass(frozen=True)
class CompetitionEntryFacts:
    # The caller MUST derive these from trusted server-side sources.
    authenticated: bool
    account_active: bool
    email_verified: bool
    admission_verified: bool | None
    competition_status: str | None
    applications_open_at: datetime | None
    applications_close_at: datetime | None
    evaluated_at: datetime
    # Only a result loaded by a server-side owner-scoped query may be used.
    owned_application_verified: bool = False
    application_status: str | None = None


@dataclass(frozen=True)
class CompetitionEntryDecision:
    state: str
    reason: str
    registration_open: bool
    own_application_status: str | None
    # All write capabilities deliberately remain disabled in C4.1D.
    can_view_own_application: bool
    can_start_application: bool = False
    can_update_draft: bool = False
    can_upload_materials: bool = False
    can_submit_application: bool = False


def _aware(value: datetime | None) -> bool:
    return isinstance(value, datetime) and value.tzinfo is not None and value.utcoffset() is not None


def _registration_open(facts: CompetitionEntryFacts) -> bool:
    start = facts.applications_open_at
    end = facts.applications_close_at
    now = facts.evaluated_at
    if facts.competition_status != "registration" or not all(_aware(x) for x in (start, end, now)):
        return False
    return start.astimezone(timezone.utc) <= now.astimezone(timezone.utc) < end.astimezone(timezone.utc)


def _decision(
    state: str,
    reason: str,
    *,
    registration_open: bool,
    own_application_status: str | None = None,
) -> CompetitionEntryDecision:
    return CompetitionEntryDecision(
        state=state, reason=reason, registration_open=registration_open,
        own_application_status=own_application_status,
        can_view_own_application=(own_application_status is not None),
    )


def assess_competition_entry(facts: CompetitionEntryFacts) -> CompetitionEntryDecision:
    """Produce UI hints only; NEVER use the returned flags as write authority.

    Unknown/untrusted admission or ownership is denied. No automatic role
    grant is derived from portal learner role, URL, or contest navigation.
    """
    # Require literal bool True: a truthy string or integer is not proof.
    if facts.authenticated is not True:
        return _decision("sign_in_required", "auth.required", registration_open=False)
    if facts.account_active is not True:
        return _decision("account_inactive", "auth.account_inactive", registration_open=False)
    if facts.email_verified is not True:
        return _decision("email_verification_required", "auth.email_unverified", registration_open=False)

    open_now = _registration_open(facts)
    if facts.owned_application_verified is True:
        if facts.application_status not in KNOWN_APPLICATION_STATES:
            return _decision("data_inconsistent", "application.invalid_state", registration_open=open_now)
        return _decision(
            "existing_application_read_only", "competition.backend_not_qualified",
            registration_open=open_now, own_application_status=facts.application_status,
        )
    # Never reflect an unowned application status to the caller.
    if facts.application_status is not None:
        return _decision("ownership_unverified", "application.ownership_unverified", registration_open=open_now)

    if facts.competition_status is None:
        return _decision("competition_unconfigured", "competition.not_configured", registration_open=False)
    if facts.admission_verified is not True:
        return _decision("admission_not_verified", "competition.admission_not_verified", registration_open=open_now)
    if not open_now:
        return _decision("registration_closed", "competition.registration_closed", registration_open=False)
    return _decision(
        "eligible_read_only", "competition.backend_not_qualified", registration_open=True,
    )

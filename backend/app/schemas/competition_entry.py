"""Minimal own-entry contract. Values follow existing DB checks/read models."""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel


class CompetitionMembershipStateView(BaseModel):
    role_code: Literal["competition_participant", "competition_expert", "competition_committee"]
    state: Literal["pending", "approved", "rejected", "revoked"]


class CompetitionEntryUiView(BaseModel):
    state: str
    reason: str
    registration_open: bool
    can_view_own_application: bool
    can_start_application: Literal[False] = False
    can_update_draft: Literal[False] = False
    can_upload_materials: Literal[False] = False
    can_submit_application: Literal[False] = False


class CompetitionEntryStatusView(BaseModel):
    competition_exists: bool
    competition_status: Literal["draft", "registration", "review", "final", "closed", "archived"] | None
    timezone: str | None
    applications_open_at: datetime | None
    applications_close_at: datetime | None
    evaluated_at: datetime
    memberships: list[CompetitionMembershipStateView]
    admission_verified: bool
    role_scope_state: str | None
    application_status: Literal[
        "draft", "submitted", "under_review", "correction_requested", "admitted", "rejected", "withdrawn",
    ] | None
    ui: CompetitionEntryUiView

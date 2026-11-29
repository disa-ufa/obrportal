from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class CompetitionDraftPut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_version: int | None = Field(default=None, ge=1, strict=True)
    position: str | None = Field(default=None, max_length=255)
    organization_name: str | None = Field(default=None, max_length=512)
    municipality: str | None = Field(default=None, max_length=255)


class CompetitionApplicationView(BaseModel):
    id: str
    status: str
    version: int
    position: str | None = None
    organization_name: str | None = None
    municipality: str | None = None


class CompetitionSubmitPost(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_version: int = Field(ge=1, strict=True)


class CompetitionConsentAccept(BaseModel):
    model_config = ConfigDict(extra="forbid")

    accepted: bool = Field(strict=True)
    revision_id: str = Field(min_length=1, max_length=128, strict=True)


class CompetitionConsentView(BaseModel):
    revision_id: str
    document_id: str
    version: str
    content_type: str
    content_encoding: str = "base64"
    content_base64: str
    content_sha256: str
    effective_at: datetime


class CompetitionConsentAcceptanceView(BaseModel):
    consent_id: str
    revision_id: str
    consented_at: datetime

"""Source-only HTTP payloads. No storage/ownership/security fields are client-assigned."""
from pydantic import BaseModel, ConfigDict, Field, model_validator


class MaterialUploadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    slot_key: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
    material_type: str = Field(min_length=1, max_length=64)
    original_filename: str = Field(min_length=1, max_length=255)
    declared_content_type: str = Field(min_length=1, max_length=255)
    declared_size: int = Field(strict=True, ge=1)
    expected_application_version: int = Field(strict=True, ge=1)
    material_id: str | None = Field(default=None, min_length=1, max_length=128)
    expected_material_version: int | None = Field(default=None, strict=True, ge=1)

    @model_validator(mode="after")
    def replacement_pair(self):
        if (self.material_id is None) != (self.expected_material_version is None):
            raise ValueError("replacement_requires_material_and_version")
        return self


class MaterialOperationView(BaseModel):
    operation_id: str
    material_id: str
    material_version_id: str
    version_number: int
    technical_status: str
    application_version: int
    requires_reconciliation: bool = False


class MaterialVersionView(BaseModel):
    id: str
    material_id: str
    operation_id: str
    version_number: int
    previous_version_id: str | None
    technical_status: str
    original_filename: str
    size_bytes: int | None
    sha256: str | None
    detected_content_type: str | None
    created_at: str
    ready_at: str | None


class MaterialView(BaseModel):
    id: str
    slot_key: str
    material_type: str
    version: int
    current_version_id: str | None


class MaterialPreflightView(BaseModel):
    allowed: bool
    max_file_bytes: int
    max_files: int
    max_total_bytes: int
    max_pending_operations: int


class MaterialDownloadContract(BaseModel):
    """Future authorized download only. No HTTP file-serving route is registered."""
    material_id: str
    material_version_id: str
    content_disposition: str = "attachment"
    cache_control: str = "private, no-store"
    real_download_enabled: bool = False

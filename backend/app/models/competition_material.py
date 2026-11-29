"""Source-only material metadata. No upload policy or storage implementation."""
from datetime import datetime
from uuid import uuid4
from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint, Integer, String, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, utcnow


class CompetitionMaterial(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "competition_materials"
    __table_args__ = (
        UniqueConstraint("id", "application_id", "competition_id", name="uq_cm_application"),
        UniqueConstraint("application_id", "slot_key", name="uq_cm_slot"),
        ForeignKeyConstraint(["application_id", "competition_id"], ["competition_applications.id", "competition_applications.competition_id"], name="fk_cm_application", ondelete="RESTRICT"),
        ForeignKeyConstraint(["current_version_id", "id", "current_version_status"], ["competition_material_versions.id", "competition_material_versions.material_id", "competition_material_versions.technical_status"], name="fk_cm_current_ready", ondelete="RESTRICT", use_alter=True),
        CheckConstraint("version >= 1", name="ck_cm_version"),
        CheckConstraint("length(trim(slot_key)) > 0 AND length(trim(material_type)) > 0", name="ck_cm_identity"),
        CheckConstraint("current_version_status = 'ready'", name="ck_cm_current_ready"),
    )
    application_id: Mapped[str] = mapped_column(String(), index=True)
    competition_id: Mapped[str] = mapped_column(String(), index=True)
    slot_key: Mapped[str] = mapped_column(String(128))
    material_type: Mapped[str] = mapped_column(String(64))
    version: Mapped[int] = mapped_column(Integer, default=1)
    current_version_id: Mapped[str | None] = mapped_column(String(), nullable=True)
    current_version_status: Mapped[str] = mapped_column(String(32), default="ready", server_default=text("'ready'"))


class CompetitionMaterialVersion(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "competition_material_versions"
    __table_args__ = (
        UniqueConstraint("material_id", "version_number", name="uq_cmv_number"),
        UniqueConstraint("operation_id", name="uq_cmv_operation"),
        UniqueConstraint("storage_key", name="uq_cmv_storage_key"),
        UniqueConstraint("id", "material_id", "version_number", name="uq_cmv_previous_target"),
        UniqueConstraint("id", "material_id", "technical_status", name="uq_cmv_current_target"),
        UniqueConstraint("id", "material_id", "application_id", "technical_status", name="uq_cmv_snapshot_target"),
        UniqueConstraint("id", "application_id", name="uq_cmv_audit_target"),
        ForeignKeyConstraint(["material_id", "application_id", "competition_id"], ["competition_materials.id", "competition_materials.application_id", "competition_materials.competition_id"], name="fk_cmv_material", ondelete="RESTRICT"),
        ForeignKeyConstraint(["application_id", "uploaded_by_user_id", "competition_id"], ["competition_applications.id", "competition_applications.user_id", "competition_applications.competition_id"], name="fk_cmv_uploader_owner", ondelete="RESTRICT"),
        ForeignKeyConstraint(["previous_version_id", "material_id", "previous_version_number"], ["competition_material_versions.id", "competition_material_versions.material_id", "competition_material_versions.version_number"], name="fk_cmv_previous", ondelete="RESTRICT"),
        CheckConstraint("version_number >= 1", name="ck_cmv_number"),
        CheckConstraint("(version_number = 1 AND previous_version_id IS NULL AND previous_version_number IS NULL) OR (version_number > 1 AND previous_version_id IS NOT NULL AND previous_version_number IS NOT NULL AND previous_version_number = version_number - 1)", name="ck_cmv_previous"),
        CheckConstraint("technical_status IN ('reserved','receiving','quarantined','ready','failed','rejected_security','commit_unknown')", name="ck_cmv_status"),
        CheckConstraint("size_bytes IS NULL OR size_bytes > 0", name="ck_cmv_size"),
        CheckConstraint("sha256 IS NULL OR sha256 ~ '^[0-9a-f]{64}$'", name="ck_cmv_sha256"),
        CheckConstraint("length(trim(operation_id)) > 0 AND length(trim(original_filename)) > 0", name="ck_cmv_operation_name"),
        CheckConstraint("(storage_backend IS NULL AND storage_key IS NULL) OR (storage_backend IS NOT NULL AND storage_key IS NOT NULL AND length(trim(storage_backend)) > 0 AND length(storage_key) > 0 AND left(storage_key, 1) <> '/' AND position(chr(92) in storage_key) = 0 AND storage_key !~ '(^|/)\\.\\.(/|$)' AND storage_key !~ '[[:cntrl:]]')", name="ck_cmv_storage_identity"),
        CheckConstraint("technical_status = 'ready' OR ready_at IS NULL", name="ck_cmv_ready_time"),
        CheckConstraint("technical_status <> 'ready' OR (storage_backend IS NOT NULL AND storage_key IS NOT NULL AND size_bytes IS NOT NULL AND sha256 IS NOT NULL AND detected_content_type IS NOT NULL AND length(trim(detected_content_type)) > 0 AND ready_at IS NOT NULL AND ready_at >= created_at AND validation_result IS NOT NULL AND jsonb_typeof(validation_result) = 'object' AND validation_result->>'decision' IS NOT NULL AND validation_result->>'decision' = 'passed')", name="ck_cmv_ready_evidence"),
    )
    material_id: Mapped[str] = mapped_column(String(), index=True)
    application_id: Mapped[str] = mapped_column(String(), index=True)
    competition_id: Mapped[str] = mapped_column(String())
    version_number: Mapped[int] = mapped_column(Integer)
    previous_version_id: Mapped[str | None] = mapped_column(String(), nullable=True)
    previous_version_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    operation_id: Mapped[str] = mapped_column(String(36), default=lambda: str(uuid4()))
    technical_status: Mapped[str] = mapped_column(String(32), default="reserved", server_default=text("'reserved'"))
    original_filename: Mapped[str] = mapped_column(String(255))
    storage_backend: Mapped[str | None] = mapped_column(String(64), nullable=True)
    storage_key: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    size_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    declared_content_type: Mapped[str | None] = mapped_column(String(255), nullable=True)
    detected_content_type: Mapped[str | None] = mapped_column(String(255), nullable=True)
    uploaded_by_user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    ready_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    validation_result: Mapped[dict | None] = mapped_column(JSONB, nullable=True)


class CompetitionSubmissionMaterial(Base):
    """N immutable version references per one application_submitted event."""
    __tablename__ = "competition_submission_materials"
    __table_args__ = (
        UniqueConstraint("submission_event_id", "material_id", name="uq_csm_material"),
        ForeignKeyConstraint(["submission_event_id", "application_id", "submission_event_type"], ["competition_application_events.id", "competition_application_events.application_id", "competition_application_events.event_type"], name="fk_csm_submission", ondelete="RESTRICT"),
        ForeignKeyConstraint(["material_version_id", "material_id", "application_id", "version_status"], ["competition_material_versions.id", "competition_material_versions.material_id", "competition_material_versions.application_id", "competition_material_versions.technical_status"], name="fk_csm_ready_version", ondelete="RESTRICT"),
        CheckConstraint("submission_event_type = 'application_submitted' AND version_status = 'ready'", name="ck_csm_discriminators"),
    )
    submission_event_id: Mapped[str] = mapped_column(String(), primary_key=True)
    material_version_id: Mapped[str] = mapped_column(String(), primary_key=True)
    application_id: Mapped[str] = mapped_column(String(), index=True)
    material_id: Mapped[str] = mapped_column(String())
    submission_event_type: Mapped[str] = mapped_column(String(64), default="application_submitted", server_default=text("'application_submitted'"))
    version_status: Mapped[str] = mapped_column(String(32), default="ready", server_default=text("'ready'"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

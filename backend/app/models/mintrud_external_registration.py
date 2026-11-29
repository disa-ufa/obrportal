"""Persistent external Mintrud registration receipt mappings.

The Alembic migration owns PostgreSQL triggers and expression indexes.
These models do not authorize writes or create database objects.
"""

from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class MintrudExternalRegistrationOperation(Base):
    __tablename__ = "mintrud_external_registration_operations"

    __table_args__ = (
        CheckConstraint(
            "external_set_id ~ '^[1-9][0-9]{0,31}$'",
            name="ck_mintrud_ext_op_set",
        ),
        CheckConstraint(
            "expected_snapshot_sha256 ~ '^[0-9a-f]{64}$' "
            "AND evidence_sha256 ~ '^[0-9a-f]{64}$' "
            "AND request_sha256 ~ '^[0-9a-f]{64}$'",
            name="ck_mintrud_ext_op_hashes",
        ),
        CheckConstraint(
            "record_count BETWEEN 1 AND 100",
            name="ck_mintrud_ext_op_count",
        ),
        CheckConstraint(
            "jsonb_typeof(request_json) = 'object' "
            "AND jsonb_typeof(evidence_manifest) = 'object'",
            name="ck_mintrud_ext_op_json",
        ),
    )

    operation_id: Mapped[str] = mapped_column(
        String(36), primary_key=True
    )

    protocol_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey(
            "mintrud_knowledge_protocols.id",
            ondelete="RESTRICT",
        ),
        nullable=False,
        unique=True,
    )

    actor_user_id: Mapped[str] = mapped_column(
        String(),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )

    external_set_id: Mapped[str] = mapped_column(
        String(32), nullable=False, unique=True
    )

    registered_on: Mapped[date] = mapped_column(
        Date, nullable=False
    )

    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )

    expected_snapshot_sha256: Mapped[str] = mapped_column(
        String(64), nullable=False
    )

    evidence_sha256: Mapped[str] = mapped_column(
        String(64), nullable=False
    )

    request_sha256: Mapped[str] = mapped_column(
        String(64), nullable=False
    )

    request_json: Mapped[dict] = mapped_column(
        JSONB, nullable=False
    )

    evidence_manifest: Mapped[dict] = mapped_column(
        JSONB, nullable=False
    )

    record_count: Mapped[int] = mapped_column(
        Integer, nullable=False
    )

    audit_event_id: Mapped[str] = mapped_column(
        String(),
        ForeignKey("audit_events.id", ondelete="RESTRICT"),
        nullable=False,
        unique=True,
    )


class MintrudExternalRegistrationRecord(Base):
    __tablename__ = "mintrud_external_registration_records"

    __table_args__ = (
        Index(
            "ix_mintrud_ext_records_operation",
            "operation_id",
        ),
        CheckConstraint(
            "external_id ~ '^[1-9][0-9]{0,31}$'",
            name="ck_mintrud_ext_record_number",
        ),
        CheckConstraint(
            "previous_status IN "
            "('approved', 'pending_data', 'ready') "
            "AND approval_preserved = "
            "(previous_status = 'approved')",
            name="ck_mintrud_ext_record_status",
        ),
        CheckConstraint(
            "before_sha256 ~ '^[0-9a-f]{64}$' "
            "AND after_sha256 ~ '^[0-9a-f]{64}$'",
            name="ck_mintrud_ext_record_hashes",
        ),
    )

    obligation_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey(
            "registry_obligations.id",
            ondelete="RESTRICT",
        ),
        primary_key=True,
    )

    operation_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey(
            "mintrud_external_registration_operations.operation_id",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )

    member_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey(
            "mintrud_knowledge_protocol_members.id",
            ondelete="RESTRICT",
        ),
        nullable=False,
        unique=True,
    )

    enrollment_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey(
            "enrollments.id",
            ondelete="RESTRICT",
        ),
        nullable=False,
        unique=True,
    )

    external_id: Mapped[str] = mapped_column(
        String(32), nullable=False, unique=True
    )

    previous_status: Mapped[str] = mapped_column(
        String(32), nullable=False
    )

    approval_preserved: Mapped[bool] = mapped_column(
        Boolean, nullable=False
    )

    before_sha256: Mapped[str] = mapped_column(
        String(64), nullable=False
    )

    after_sha256: Mapped[str] = mapped_column(
        String(64), nullable=False
    )

    audit_event_id: Mapped[str] = mapped_column(
        String(),
        ForeignKey("audit_events.id", ondelete="RESTRICT"),
        nullable=False,
        unique=True,
    )

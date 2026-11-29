from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint, Index, String, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, UUIDPrimaryKeyMixin, utcnow


class CompetitionApplicationEvent(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "competition_application_events"

    revision_id: Mapped[str | None] = mapped_column(String(), nullable=True)
    consent_id: Mapped[str | None] = mapped_column(String(), nullable=True)

    material_version_id: Mapped[str | None] = mapped_column(String(), nullable=True)
    material_snapshot_state: Mapped[str | None] = mapped_column(String(16), nullable=True)
    material_snapshot_sealed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        UniqueConstraint("id", "application_id", "event_type", name="uq_cae_submission_identity"),
        ForeignKeyConstraint(["material_version_id", "application_id"], ["competition_material_versions.id", "competition_material_versions.application_id"], name="fk_cae_material_version", ondelete="RESTRICT", use_alter=True),
        CheckConstraint("(material_snapshot_state IS NULL AND material_snapshot_sealed_at IS NULL) OR (material_snapshot_state IS NOT NULL AND event_type = 'application_submitted' AND ((material_snapshot_state = 'building' AND material_snapshot_sealed_at IS NULL) OR (material_snapshot_state = 'sealed' AND material_snapshot_sealed_at IS NOT NULL)))", name="ck_cae_material_seal"),
        CheckConstraint("event_type NOT IN ('material_reserved','material_ready','material_replaced','material_rejected') OR material_version_id IS NOT NULL", name="ck_cae_material_subject", postgresql_not_valid=True),
        ForeignKeyConstraint(["consent_id", "application_id", "revision_id", "actor_user_id"], ["competition_application_consents.id", "competition_application_consents.application_id", "competition_application_consents.revision_id", "competition_application_consents.actor_user_id"], name="fk_cae_consent_evidence", ondelete="RESTRICT"),
        ForeignKeyConstraint(["revision_id"], ["competition_consent_revisions.id"], name="fk_cae_revision", ondelete="RESTRICT"),
        CheckConstraint("(revision_id IS NULL AND consent_id IS NULL) OR (revision_id IS NOT NULL AND consent_id IS NOT NULL AND actor_user_id IS NOT NULL)", name="ck_cae_evidence_pair"),
        CheckConstraint("event_type NOT IN ('consent_accepted','application_submitted') OR (consent_id IS NOT NULL AND revision_id IS NOT NULL AND actor_user_id IS NOT NULL)", name="ck_cae_new_evidence", postgresql_not_valid=True),
        Index("uq_cae_submission", "application_id", unique=True, postgresql_where=text("event_type = 'application_submitted'")),
        Index("uq_cae_acceptance", "consent_id", unique=True, postgresql_where=text("event_type = 'consent_accepted'")),
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    application_id: Mapped[str] = mapped_column(
        ForeignKey("competition_applications.id", ondelete="RESTRICT"),
        index=True,
        nullable=False,
    )

    actor_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True,
    )

    event_type: Mapped[str] = mapped_column(
        String(64), nullable=False
    )

    previous_status: Mapped[str | None] = mapped_column(
        String(32), nullable=True
    )

    new_status: Mapped[str | None] = mapped_column(
        String(32), nullable=True
    )


class CompetitionApplicationConsent(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "competition_application_consents"

    application_id: Mapped[str] = mapped_column(
        ForeignKey("competition_applications.id", ondelete="RESTRICT"),
        index=True,
        nullable=False,
    )

    revision_id: Mapped[str | None] = mapped_column(String(), nullable=True)
    actor_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=True)
    competition_id: Mapped[str | None] = mapped_column(String(), nullable=True)
    acceptance_method: Mapped[str | None] = mapped_column(String(64), nullable=True)

    __table_args__ = (
        UniqueConstraint("application_id", "revision_id", name="uq_cac_acceptance"),
        UniqueConstraint("id", "application_id", "revision_id", "actor_user_id", name="uq_cac_evidence"),
        ForeignKeyConstraint(["application_id", "actor_user_id", "competition_id"], ["competition_applications.id", "competition_applications.user_id", "competition_applications.competition_id"], name="fk_cac_owner", ondelete="RESTRICT"),
        ForeignKeyConstraint(["revision_id", "competition_id", "consent_version", "consent_text_sha256"], ["competition_consent_revisions.id", "competition_consent_revisions.competition_id", "competition_consent_revisions.version", "competition_consent_revisions.content_sha256"], name="fk_cac_revision_evidence", ondelete="RESTRICT"),
        CheckConstraint("(revision_id IS NULL AND actor_user_id IS NULL AND competition_id IS NULL AND acceptance_method IS NULL) OR (revision_id IS NOT NULL AND actor_user_id IS NOT NULL AND competition_id IS NOT NULL AND acceptance_method IS NOT NULL AND acceptance_method = 'authenticated_explicit_confirmation')", name="ck_cac_legacy_or_trusted"),
        Index("ix_cac_revision", "revision_id"),
    )

    consent_version: Mapped[str] = mapped_column(
        String(64), nullable=False
    )

    consent_text_sha256: Mapped[str] = mapped_column(
        String(64), nullable=False
    )

    consented_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

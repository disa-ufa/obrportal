"""Source-only consent editions. No approved edition is seeded here."""
from datetime import datetime
from hashlib import sha256
from sqlalchemy import CheckConstraint, DateTime, ForeignKey, LargeBinary, String, Text, UniqueConstraint, event
from sqlalchemy.orm import Mapped, mapped_column
from app.models.base import Base, UUIDPrimaryKeyMixin, utcnow


class CompetitionConsentRevision(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "competition_consent_revisions"
    __table_args__ = (
        UniqueConstraint("document_id", "version", name="uq_ccr_document_version"),
        UniqueConstraint("id", "competition_id", name="uq_ccr_id_competition"),
        UniqueConstraint("id", "competition_id", "version", "content_sha256", name="uq_ccr_evidence"),
        UniqueConstraint("id", "competition_id", "content_sha256", name="uq_ccr_registration_evidence"),
        CheckConstraint("content_sha256 = encode(sha256(content), 'hex')", name="ck_ccr_hash"),
        CheckConstraint("length(content) > 0 AND length(btrim(document_id)) > 0 AND length(btrim(version)) > 0 AND length(btrim(approval_details)) > 0 AND ((publication_mode = 'approved' AND approval_document_id IS NOT NULL AND length(btrim(approval_document_id)) > 0) OR (publication_mode = 'local_test' AND approval_document_id IS NULL AND approval_details LIKE 'LOCAL TEST ONLY:%' AND convert_from(content, 'UTF8') LIKE 'РАБОЧАЯ ТЕСТОВАЯ РЕДАКЦИЯ%'))", name="ck_ccr_required"),
        CheckConstraint("publication_mode IN ('approved', 'local_test')", name="ck_ccr_publication_mode"),
        CheckConstraint("(revoked_at IS NULL AND revoked_by_user_id IS NULL AND revocation_reason IS NULL) OR (revoked_at IS NOT NULL AND revoked_by_user_id IS NOT NULL AND revocation_reason IS NOT NULL AND length(trim(revocation_reason)) > 0 AND revoked_at >= registered_at)", name="ck_ccr_revocation"),
    )
    competition_id: Mapped[str] = mapped_column(ForeignKey("competitions.id", ondelete="RESTRICT"), index=True)
    document_id: Mapped[str] = mapped_column(String(120))
    version: Mapped[str] = mapped_column(String(64))
    content_type: Mapped[str] = mapped_column(String(128))
    content: Mapped[bytes] = mapped_column(LargeBinary)
    content_sha256: Mapped[str] = mapped_column(String(64))
    effective_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    publication_mode: Mapped[str] = mapped_column(String(32), default="approved", server_default="approved")
    approval_document_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    approval_details: Mapped[str] = mapped_column(Text)
    registered_by_user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    registered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_by_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    revocation_reason: Mapped[str | None] = mapped_column(Text)


@event.listens_for(CompetitionConsentRevision, "before_insert")
def compute_revision_hash(mapper, connection, target):
    target.content_sha256 = sha256(target.content).hexdigest()

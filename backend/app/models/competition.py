from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    ForeignKeyConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import (
    Base,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
)


from app.models.competition_consent_revision import CompetitionConsentRevision


class Competition(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "competitions"

    __table_args__ = (
        ForeignKeyConstraint(["active_consent_revision_id", "id"], ["competition_consent_revisions.id", "competition_consent_revisions.competition_id"], name="fk_competition_active_consent", ondelete="RESTRICT", use_alter=True),
        CheckConstraint(
            "status IN ('draft', 'registration', 'review', "
            "'final', 'closed', 'archived')",
            name="ck_competitions_status",
        ),
    )

    active_consent_revision_id: Mapped[str | None] = mapped_column(String(), nullable=True)

    slug: Mapped[str] = mapped_column(
        String(120),
        unique=True,
        index=True,
        nullable=False,
    )

    title: Mapped[str] = mapped_column(
        String(512),
        nullable=False,
    )

    status: Mapped[str] = mapped_column(
        String(32),
        default="draft",
        nullable=False,
    )

    timezone: Mapped[str] = mapped_column(
        String(64),
        default="Asia/Yekaterinburg",
        nullable=False,
    )

    applications_open_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    applications_close_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )


class CompetitionApplication(
    Base,
    UUIDPrimaryKeyMixin,
    TimestampMixin,
):
    __tablename__ = "competition_applications"

    __table_args__ = (
        UniqueConstraint("id", "user_id", "competition_id", name="uq_ca_owner_competition"),
        UniqueConstraint("id", "competition_id", name="uq_ca_id_competition"),
        UniqueConstraint(
            "competition_id",
            "user_id",
            name="uq_competition_application_user",
        ),
        CheckConstraint(
            "status IN ('draft', 'submitted', 'under_review', "
            "'correction_requested', 'admitted', 'rejected', "
            "'withdrawn')",
            name="ck_competition_applications_status",
        ),
        CheckConstraint(
            "version >= 1",
            name="ck_competition_applications_version",
        ),
    )

    competition_id: Mapped[str] = mapped_column(
        ForeignKey("competitions.id", ondelete="RESTRICT"),
        index=True,
        nullable=False,
    )

    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        index=True,
        nullable=False,
    )

    status: Mapped[str] = mapped_column(
        String(32),
        default="draft",
        nullable=False,
    )

    version: Mapped[int] = mapped_column(
        Integer,
        default=1,
        nullable=False,
    )

    full_name_snapshot: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )

    email_snapshot: Mapped[str | None] = mapped_column(
        String(320),
        nullable=True,
    )

    position: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )

    organization_name: Mapped[str | None] = mapped_column(
        String(512),
        nullable=True,
    )

    municipality: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )

    submitted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

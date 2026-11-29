"""Add distant-teacher competition tables.

Source-only candidate. Requires separate approval and verified backup
before applying to any PostgreSQL database.
"""

from alembic import op
import sqlalchemy as sa

revision = "20261122_distant_teacher_c32b3"
down_revision = "20261117_enrollment_employment"
branch_labels = None
depends_on = None


def _id():
    return sa.Column("id", sa.String(), primary_key=True, nullable=False)


def _timestamp(name):
    return sa.Column(name, sa.DateTime(timezone=True), nullable=False)


def upgrade():
    op.create_table(
        "competitions",
        _id(),
        _timestamp("created_at"),
        _timestamp("updated_at"),
        sa.Column("slug", sa.String(120), nullable=False),
        sa.Column("title", sa.String(512), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("timezone", sa.String(64), nullable=False),
        sa.Column(
            "applications_open_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column(
            "applications_close_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'registration', 'review', "
            "'final', 'closed', 'archived')",
            name="ck_competitions_status",
        ),
    )
    op.create_index(
        "ix_competitions_slug",
        "competitions",
        ["slug"],
        unique=True,
    )

    op.create_table(
        "competition_applications",
        _id(),
        _timestamp("created_at"),
        _timestamp("updated_at"),
        sa.Column("competition_id", sa.String(), nullable=False),
        sa.Column("user_id", sa.String(), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("full_name_snapshot", sa.String(255)),
        sa.Column("email_snapshot", sa.String(320)),
        sa.Column("position", sa.String(255)),
        sa.Column("organization_name", sa.String(512)),
        sa.Column("municipality", sa.String(255)),
        sa.Column(
            "submitted_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.ForeignKeyConstraint(
            ["competition_id"],
            ["competitions.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint(
            "competition_id",
            "user_id",
            name="uq_competition_application_user",
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'submitted', 'under_review', "
            "'correction_requested', 'admitted', 'rejected', "
            "'withdrawn')",
            name="ck_competition_applications_status",
        ),
        sa.CheckConstraint(
            "version >= 1",
            name="ck_competition_applications_version",
        ),
    )
    op.create_index(
        "ix_competition_applications_competition_id",
        "competition_applications",
        ["competition_id"],
    )
    op.create_index(
        "ix_competition_applications_user_id",
        "competition_applications",
        ["user_id"],
    )

    op.create_table(
        "competition_application_events",
        _id(),
        _timestamp("created_at"),
        sa.Column("application_id", sa.String(), nullable=False),
        sa.Column("actor_user_id", sa.String()),
        sa.Column("event_type", sa.String(64), nullable=False),
        sa.Column("previous_status", sa.String(32)),
        sa.Column("new_status", sa.String(32)),
        sa.ForeignKeyConstraint(
            ["application_id"],
            ["competition_applications.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["actor_user_id"],
            ["users.id"],
            ondelete="RESTRICT",
        ),
    )
    op.create_index(
        "ix_competition_application_events_application_id",
        "competition_application_events",
        ["application_id"],
    )

    op.create_table(
        "competition_application_consents",
        _id(),
        sa.Column("application_id", sa.String(), nullable=False),
        sa.Column("consent_version", sa.String(64), nullable=False),
        sa.Column("consent_text_sha256", sa.String(64), nullable=False),
        _timestamp("consented_at"),
        sa.ForeignKeyConstraint(
            ["application_id"],
            ["competition_applications.id"],
            ondelete="RESTRICT",
        ),
    )
    op.create_index(
        "ix_competition_application_consents_application_id",
        "competition_application_consents",
        ["application_id"],
    )


def downgrade():
    op.drop_index(
        "ix_competition_application_consents_application_id",
        table_name="competition_application_consents",
    )
    op.drop_table("competition_application_consents")

    op.drop_index(
        "ix_competition_application_events_application_id",
        table_name="competition_application_events",
    )
    op.drop_table("competition_application_events")

    op.drop_index(
        "ix_competition_applications_user_id",
        table_name="competition_applications",
    )
    op.drop_index(
        "ix_competition_applications_competition_id",
        table_name="competition_applications",
    )
    op.drop_table("competition_applications")

    op.drop_index(
        "ix_competitions_slug",
        table_name="competitions",
    )
    op.drop_table("competitions")

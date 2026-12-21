"""Add independent intake preference; do not reopen historically closed intake."""
from alembic import op

revision = "20261216_competition_intake"
down_revision = "20261216_expert_registration"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        ALTER TABLE public.competition_workspace_settings
        ADD COLUMN applications_enabled boolean NOT NULL DEFAULT false
    """)
    # Preserve the old effective open state, not just the old stage.
    # A previously closed or future contest remains disabled until explicit action.
    op.execute("""
        UPDATE public.competition_workspace_settings w
        SET applications_enabled = true
        FROM public.competitions c
        WHERE c.id=w.competition_id AND c.status='registration'
          AND c.applications_open_at <= statement_timestamp()
          AND statement_timestamp() < c.applications_close_at
    """)


def downgrade():
    raise RuntimeError("Intake preference must be preserved; use a reviewed compatible forward repair")

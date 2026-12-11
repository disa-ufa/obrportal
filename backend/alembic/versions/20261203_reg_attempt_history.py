"""Preserve historical registration attempts and enforce one live intent."""

from alembic import op

revision = "20261203_reg_attempt_history"
down_revision = "20261203_competition_reg_intent"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""ALTER TABLE public.competition_registration_intents DROP CONSTRAINT uq_cri_contest_user""")
    op.execute("""CREATE UNIQUE INDEX uq_cri_contest_user_active ON public.competition_registration_intents (competition_id, user_id) WHERE status IN ('awaiting_email', 'submitted')""")
    op.execute("""CREATE INDEX ix_cri_contest_user_history ON public.competition_registration_intents (competition_id, user_id, created_at)""")

def downgrade():
    raise RuntimeError(
        "Preserve historical consent evidence; "
        "use a reviewed forward migration."
    )

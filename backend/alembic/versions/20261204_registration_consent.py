"""Choose registration consent independently from competition-work consent."""
from alembic import op

revision = "20261204_registration_consent"
down_revision = "20261204_competition_rules"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        ALTER TABLE public.competitions
        ADD COLUMN active_registration_consent_revision_id varchar
    """)
    op.execute("""
        ALTER TABLE public.competitions
        ADD CONSTRAINT fk_competition_registration_consent
        FOREIGN KEY (active_registration_consent_revision_id, id)
        REFERENCES public.competition_consent_revisions(id, competition_id)
        ON DELETE RESTRICT
    """)


def downgrade():
    op.execute("""
        ALTER TABLE public.competitions
        DROP CONSTRAINT fk_competition_registration_consent
    """)
    op.execute("""
        ALTER TABLE public.competitions
        DROP COLUMN active_registration_consent_revision_id
    """)

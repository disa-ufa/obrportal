"""Extend contest registration intents to participant or expert.
Preserve all existing rows and membership/consent evidence.
"""
from alembic import op

revision = "20261216_expert_registration"
down_revision = "20261204_reg3c_local"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        ALTER TABLE public.competition_registration_intents
        ADD COLUMN requested_role varchar(64) NOT NULL DEFAULT 'competition_participant',
        ADD CONSTRAINT ck_cri_requested_role CHECK (
            requested_role IN ('competition_participant','competition_expert')
        )
    """)
    # Existing role-independent FK and one-active-intent index remain in place.
    # Reject any mismatch between the persisted request and its linked membership.
    op.execute("""
        ALTER TABLE public.competition_memberships
        ADD CONSTRAINT uq_cm_id_scope_role UNIQUE (id,competition_id,user_id,role_code)
    """)
    op.execute("""
        ALTER TABLE public.competition_registration_intents
        ADD CONSTRAINT fk_cri_membership_role FOREIGN KEY (
            membership_id,competition_id,user_id,requested_role
        ) REFERENCES public.competition_memberships (
            id,competition_id,user_id,role_code
        ) ON DELETE RESTRICT
    """)
    op.execute("""
        CREATE FUNCTION public.cri_requested_role_immutable()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF NEW.requested_role IS DISTINCT FROM OLD.requested_role THEN
                RAISE EXCEPTION 'registration requested role is immutable';
            END IF;
            RETURN NEW;
        END;
        $$
    """)
    op.execute("""
        CREATE TRIGGER cri_requested_role_immutable
        BEFORE UPDATE ON public.competition_registration_intents
        FOR EACH ROW EXECUTE FUNCTION public.cri_requested_role_immutable()
    """)


def downgrade():
    raise RuntimeError("Preserve registration and consent evidence; use reviewed forward repair or coordinated restore")

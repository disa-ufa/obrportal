"""Permit an explicitly configured private production pilot."""

from alembic import op

revision = "20261202_private_pilot"
down_revision = "20261202_expert_appointment"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        ALTER TABLE competition_runtime_contract
        DROP CONSTRAINT competition_runtime_contract_profile_check,
        ADD CONSTRAINT competition_runtime_contract_profile_check
        CHECK (profile IN ('full-local-v1','full-private-v1'))
    """)


def downgrade():
    raise RuntimeError(
        "Private pilot contract requires reviewed forward repair."
    )

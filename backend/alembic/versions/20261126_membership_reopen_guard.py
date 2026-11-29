"""Align membership event types with the current fail-closed transition contract.

Reopening is not implemented or authorized by this revision.
No membership rows or audit events are rewritten.
"""

from alembic import op

revision = '20261126_membership_reopen_guard'
down_revision = '20261125_mintrud_ext_receipt'
branch_labels = None
depends_on = None

UPGRADE_SQL = "ALTER TABLE public.competition_membership_events\n    DROP CONSTRAINT ck_cme_type,\n    ADD CONSTRAINT ck_cme_type CHECK (\n        event_type IN ('requested','approved','rejected','revoked')\n    )"

def upgrade():
    op.execute(UPGRADE_SQL)

def downgrade():
    raise RuntimeError("Forward repair or approved coordinated restore required")

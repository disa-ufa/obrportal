"""Allow audited expert appointment by an authorized contest manager."""

from alembic import op
from sqlalchemy import text

revision = "20261202_expert_appointment"
down_revision = "20261201_competition_local_v1"
branch_labels = None
depends_on = None


def extend_check(table, name, extra):
    connection = op.get_bind()
    expression = connection.execute(
        text("""
SELECT pg_get_expr(conbin,conrelid)
FROM pg_constraint
WHERE conrelid=to_regclass(:table)
AND conname=:name AND contype='c'
"""),
        {"table": table, "name": name},
    ).scalar_one()

    op.drop_constraint(name, table, type_="check")
    op.create_check_constraint(
        name, table, "(" + expression + ") OR (" + extra + ")"
    )


def upgrade():
    extend_check(
        "competition_memberships",
        "ck_cm_request_owner",
        """role_code='competition_expert'
        AND requested_by_user_id<>user_id
        AND requested_by_user_id=verified_by_user_id
        AND state IN ('approved','revoked')
        AND requested_at>=created_at
        AND updated_at>=created_at
        AND verified_at>=requested_at"""
    )
    extend_check(
        "competition_membership_events",
        "ck_cme_type",
        "event_type='appointed'"
    )
    extend_check(
        "competition_membership_events",
        "ck_cme_transition",
        """event_type='appointed'
        AND previous_state IS NULL
        AND new_state='approved'
        AND membership_version=1
        AND actor_user_id<>user_id"""
    )

    op.execute("""
CREATE FUNCTION competition_expert_appointment_guard()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.event_type='appointed' AND NOT EXISTS (
        SELECT 1 FROM competition_memberships m
        WHERE m.id=NEW.membership_id
        AND m.competition_id=NEW.competition_id
        AND m.user_id=NEW.user_id
        AND m.role_code='competition_expert'
        AND m.state='approved'
        AND m.version=1
        AND m.requested_by_user_id=NEW.actor_user_id
        AND m.verified_by_user_id=NEW.actor_user_id
    ) THEN
        RAISE EXCEPTION 'invalid expert appointment evidence';
    END IF;
    RETURN NEW;
END $$;
""")
    op.execute("""
CREATE TRIGGER competition_expert_appointment_guard
BEFORE INSERT ON competition_membership_events
FOR EACH ROW EXECUTE FUNCTION competition_expert_appointment_guard();
""")


def downgrade():
    raise RuntimeError("Preserve appointment audit; use forward repair.")

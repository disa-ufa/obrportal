"""Local competition workspace v1. Additive; no educational rows are changed."""
from alembic import op

revision = '20261201_competition_local_v1'
down_revision = '20261126_membership_reopen_guard'
branch_labels = None
depends_on = None

SQL = """
CREATE TABLE competition_runtime_contract (
 id integer PRIMARY KEY CHECK(id=1), profile text NOT NULL CHECK(profile='full-local-v1'),
 database_name text NOT NULL, marker_sha256 text NOT NULL CHECK(marker_sha256 ~ '^[0-9a-f]{64}$')
);
CREATE TABLE competition_operator_grants (
 user_id varchar PRIMARY KEY REFERENCES users(id) ON DELETE RESTRICT,
 reviewer_user_id varchar NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
 can_create boolean NOT NULL DEFAULT false, created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 CHECK(user_id<>reviewer_user_id)
);
CREATE TABLE competition_workspace_settings (
 competition_id varchar PRIMARY KEY REFERENCES competitions(id) ON DELETE RESTRICT,
 version integer NOT NULL CHECK(version>=1), synthetic boolean NOT NULL CHECK(synthetic),
 criteria jsonb NOT NULL CHECK(jsonb_typeof(criteria)='array'),
 published_results jsonb, updated_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE competition_workflow_events (
 id varchar PRIMARY KEY, competition_id varchar NOT NULL REFERENCES competitions(id) ON DELETE RESTRICT,
 actor_user_id varchar NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
 kind varchar(64) NOT NULL, subject_id varchar, occurred_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 before_snapshot jsonb, after_snapshot jsonb, response jsonb NOT NULL,
 idempotency_key varchar(128) NOT NULL, request_sha256 varchar(64) NOT NULL,
 UNIQUE(competition_id,actor_user_id,idempotency_key),
 CHECK(request_sha256 ~ '^[0-9a-f]{64}$')
);
CREATE TABLE competition_jury_assignments (
 id varchar PRIMARY KEY, competition_id varchar NOT NULL,
 application_id varchar NOT NULL, applicant_user_id varchar NOT NULL,
 expert_user_id varchar NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
 assigned_by_user_id varchar NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
 criteria jsonb NOT NULL, scores jsonb, comment text,
 version integer NOT NULL DEFAULT 1 CHECK(version>=1), finalized boolean NOT NULL DEFAULT false,
 updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 FOREIGN KEY(application_id,applicant_user_id,competition_id)
 REFERENCES competition_applications(id,user_id,competition_id) ON DELETE RESTRICT,
 UNIQUE(application_id,expert_user_id), CHECK(applicant_user_id<>expert_user_id),
 CHECK(NOT finalized OR scores IS NOT NULL)
);
CREATE FUNCTION competition_local_event_immutable() RETURNS trigger LANGUAGE plpgsql
AS $$ BEGIN RAISE EXCEPTION 'competition workflow history is append-only'; END $$;
CREATE TRIGGER competition_local_event_immutable BEFORE UPDATE OR DELETE ON competition_workflow_events
FOR EACH ROW EXECUTE FUNCTION competition_local_event_immutable();
"""


def upgrade():
    # asyncpg executes one prepared statement at a time. Function body uses
    # internal semicolons on the same line; only statement terminators split.
    for statement in SQL.strip().split(';\n'):
        if statement.strip():
            op.execute(statement)


def downgrade():
    raise RuntimeError('Preserve competition data; use reviewed forward repair or coordinated restore')

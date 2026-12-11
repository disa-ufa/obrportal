"""Store contest registration intents before verified submission."""

from alembic import op

revision = "20261203_competition_reg_intent"
down_revision = "20261202_expert_appointment"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
CREATE TABLE public.competition_registration_intents (
    id varchar(36) PRIMARY KEY,

    competition_id varchar NOT NULL
        REFERENCES public.competitions(id)
        ON DELETE RESTRICT,

    user_id varchar NOT NULL
        REFERENCES public.users(id)
        ON DELETE RESTRICT,

    setup_token_id varchar(36) UNIQUE
        REFERENCES public.user_password_tokens(id)
        ON DELETE RESTRICT,

    last_name varchar(255) NOT NULL,
    first_name varchar(255) NOT NULL,
    middle_name varchar(255),

    email varchar(320) NOT NULL,
    phone varchar(32),

    municipality varchar(255) NOT NULL,
    organization_name varchar(512) NOT NULL,
    position varchar(255) NOT NULL,

    consent_revision_id varchar NOT NULL
        REFERENCES public.competition_consent_revisions(id)
        ON DELETE RESTRICT,

    consent_text_sha256 varchar(64) NOT NULL,

    rules_document_ref varchar(512) NOT NULL,
    rules_text_sha256 varchar(64) NOT NULL,

    accepted_at timestamptz NOT NULL,

    status varchar(32) NOT NULL
        DEFAULT 'awaiting_email',

    created_at timestamptz NOT NULL
        DEFAULT clock_timestamp(),

    updated_at timestamptz NOT NULL
        DEFAULT clock_timestamp(),

    submitted_at timestamptz,

    membership_id varchar UNIQUE,

    CONSTRAINT uq_cri_contest_user
        UNIQUE (competition_id, user_id),

    CONSTRAINT fk_cri_membership_scope
        FOREIGN KEY (
            membership_id,
            competition_id,
            user_id
        )
        REFERENCES public.competition_memberships(
            id,
            competition_id,
            user_id
        )
        ON DELETE RESTRICT,

    CONSTRAINT ck_cri_status
        CHECK (
            status IN (
                'awaiting_email',
                'submitted',
                'expired',
                'consent_changed',
                'cancelled'
            )
        ),

    CONSTRAINT ck_cri_required_fields
        CHECK (
            length(btrim(last_name)) > 0
            AND length(btrim(first_name)) > 0
            AND length(btrim(email)) > 0
            AND length(btrim(municipality)) > 0
            AND length(btrim(organization_name)) > 0
            AND length(btrim(position)) > 0
            AND length(btrim(rules_document_ref)) > 0
        ),

    CONSTRAINT ck_cri_document_hashes
        CHECK (
            consent_text_sha256 ~ '^[0-9a-f]{64}$'
            AND rules_text_sha256 ~ '^[0-9a-f]{64}$'
        ),

    CONSTRAINT ck_cri_pending_token
        CHECK (
            status <> 'awaiting_email'
            OR setup_token_id IS NOT NULL
        ),

    CONSTRAINT ck_cri_submission_evidence
        CHECK (
            (
                status = 'submitted'
                AND submitted_at IS NOT NULL
                AND membership_id IS NOT NULL
            )
            OR
            (
                status <> 'submitted'
                AND submitted_at IS NULL
                AND membership_id IS NULL
            )
        ),

    CONSTRAINT ck_cri_timestamps
        CHECK (
            updated_at >= created_at
            AND (
                submitted_at IS NULL
                OR submitted_at >= accepted_at
            )
        )
)
""")
    op.execute("""
CREATE INDEX ix_cri_contest_status
ON public.competition_registration_intents
    (competition_id, status, created_at)
""")
    op.execute("""
REVOKE ALL
ON TABLE public.competition_registration_intents
FROM PUBLIC
""")


def downgrade():
    raise RuntimeError(
        "Preserve registration and consent evidence; "
        "use a reviewed forward migration."
    )

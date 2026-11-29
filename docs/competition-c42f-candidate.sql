-- REVIEW ONLY. NOT APPLIED. No connection was opened.
-- 20261123_membership_c42f; parent 20261122_material_c38b
CREATE TABLE competition_memberships (
    id VARCHAR NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
    competition_id VARCHAR NOT NULL,
    user_id VARCHAR NOT NULL,
    role_code VARCHAR(64) NOT NULL,
    state VARCHAR(32) NOT NULL,
    requested_by_user_id VARCHAR NOT NULL,
    requested_at TIMESTAMP WITH TIME ZONE NOT NULL,
    verified_by_user_id VARCHAR,
    verified_at TIMESTAMP WITH TIME ZONE,
    rejected_by_user_id VARCHAR,
    rejected_at TIMESTAMP WITH TIME ZONE,
    revoked_by_user_id VARCHAR,
    revoked_at TIMESTAMP WITH TIME ZONE,
    version INTEGER NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT uq_cm_contest_user_role UNIQUE (competition_id, user_id, role_code),
    CONSTRAINT uq_cm_id_scope UNIQUE (id, competition_id, user_id),
    CONSTRAINT ck_cm_version CHECK (version >= 1),
    CONSTRAINT ck_cm_role CHECK (role_code IN ('competition_committee', 'competition_expert', 'competition_participant')),
    CONSTRAINT ck_cm_state CHECK (state IN ('pending', 'approved', 'rejected', 'revoked')),
    CONSTRAINT ck_cm_no_self_approval CHECK (verified_by_user_id IS NULL OR verified_by_user_id <> user_id),
    CONSTRAINT ck_cm_no_self_rejection CHECK (rejected_by_user_id IS NULL OR rejected_by_user_id <> user_id),
    CONSTRAINT ck_cm_no_self_revocation CHECK (revoked_by_user_id IS NULL OR revoked_by_user_id <> user_id),
    CONSTRAINT ck_cm_state_evidence CHECK ((
       state = 'pending' AND verified_by_user_id IS NULL AND verified_at IS NULL
           AND rejected_by_user_id IS NULL AND rejected_at IS NULL
           AND revoked_by_user_id IS NULL AND revoked_at IS NULL
     ) OR (
       state = 'approved' AND verified_by_user_id IS NOT NULL AND verified_at IS NOT NULL
           AND rejected_by_user_id IS NULL AND rejected_at IS NULL
           AND revoked_by_user_id IS NULL AND revoked_at IS NULL
     ) OR (
       state = 'rejected' AND rejected_by_user_id IS NOT NULL AND rejected_at IS NOT NULL
           AND verified_by_user_id IS NULL AND verified_at IS NULL
           AND revoked_by_user_id IS NULL AND revoked_at IS NULL
     ) OR (
       state = 'revoked' AND verified_by_user_id IS NOT NULL AND verified_at IS NOT NULL
           AND revoked_by_user_id IS NOT NULL AND revoked_at IS NOT NULL
           AND rejected_by_user_id IS NULL AND rejected_at IS NULL
           AND revoked_at >= verified_at
     )),
    FOREIGN KEY(competition_id) REFERENCES competitions (id) ON DELETE RESTRICT,
    FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE RESTRICT,
    FOREIGN KEY(requested_by_user_id) REFERENCES users (id) ON DELETE RESTRICT,
    FOREIGN KEY(verified_by_user_id) REFERENCES users (id) ON DELETE RESTRICT,
    FOREIGN KEY(rejected_by_user_id) REFERENCES users (id) ON DELETE RESTRICT,
    FOREIGN KEY(revoked_by_user_id) REFERENCES users (id) ON DELETE RESTRICT
);

CREATE TABLE competition_membership_events (
    id VARCHAR NOT NULL,
    membership_id VARCHAR NOT NULL,
    competition_id VARCHAR NOT NULL,
    user_id VARCHAR NOT NULL,
    actor_user_id VARCHAR NOT NULL,
    event_type VARCHAR(32) NOT NULL,
    previous_state VARCHAR(32),
    new_state VARCHAR(32) NOT NULL,
    membership_version INTEGER NOT NULL,
    occurred_at TIMESTAMP WITH TIME ZONE NOT NULL,
    reason VARCHAR(2048),
    decision_document_ref VARCHAR(512),
    PRIMARY KEY (id),
    CONSTRAINT fk_cme_membership_scope FOREIGN KEY(membership_id, competition_id, user_id) REFERENCES competition_memberships (id, competition_id, user_id) ON DELETE RESTRICT,
    CONSTRAINT uq_cme_membership_version UNIQUE (membership_id, membership_version),
    CONSTRAINT ck_cme_version CHECK (membership_version >= 1),
    CONSTRAINT ck_cme_type CHECK (event_type IN ('requested','approved','rejected','revoked','reopened')),
    CONSTRAINT ck_cme_state CHECK (new_state IN ('pending','approved','rejected','revoked')),
    CONSTRAINT ck_cme_previous_state CHECK (previous_state IS NULL OR previous_state IN ('pending','approved','rejected','revoked')),
    CONSTRAINT ck_cme_reason CHECK (event_type NOT IN ('rejected','revoked') OR (reason IS NOT NULL AND length(trim(reason)) > 0)),
    FOREIGN KEY(actor_user_id) REFERENCES users (id) ON DELETE RESTRICT
);

ALTER TABLE competition_membership_events ADD CONSTRAINT ck_cme_transition CHECK (
(event_type='requested' AND previous_state IS NULL AND new_state='pending' AND membership_version=1 AND actor_user_id=user_id) OR
(event_type='approved' AND previous_state IS NOT DISTINCT FROM 'pending' AND new_state='approved' AND actor_user_id<>user_id) OR
(event_type='rejected' AND previous_state IS NOT DISTINCT FROM 'pending' AND new_state='rejected' AND actor_user_id<>user_id) OR
(event_type='revoked' AND previous_state IS NOT DISTINCT FROM 'approved' AND new_state='revoked' AND actor_user_id<>user_id));

ALTER TABLE competition_memberships ADD CONSTRAINT ck_cm_request_owner CHECK (requested_by_user_id=user_id AND requested_at>=created_at AND updated_at>=created_at);

CREATE FUNCTION c42f_membership_audit_immutable() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'membership audit is append-only'; END $$;

CREATE TRIGGER c42f_membership_audit_immutable BEFORE UPDATE OR DELETE ON competition_membership_events FOR EACH ROW EXECUTE FUNCTION c42f_membership_audit_immutable();

CREATE FUNCTION c42f_membership_scope_immutable() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
IF (NEW.id,NEW.competition_id,NEW.user_id,NEW.role_code) IS DISTINCT FROM (OLD.id,OLD.competition_id,OLD.user_id,OLD.role_code) THEN RAISE EXCEPTION 'membership scope is immutable'; END IF;
RETURN NEW; END $$;

CREATE TRIGGER c42f_membership_scope_immutable BEFORE UPDATE ON competition_memberships FOR EACH ROW EXECUTE FUNCTION c42f_membership_scope_immutable();

CREATE FUNCTION c42f_membership_audit_required() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
IF NOT EXISTS (SELECT 1 FROM competition_memberships m JOIN competition_membership_events e ON e.membership_id=m.id AND e.competition_id=m.competition_id AND e.user_id=m.user_id AND e.membership_version=m.version AND e.new_state=m.state WHERE m.id=NEW.id) THEN RAISE EXCEPTION 'membership audit missing'; END IF;
RETURN NULL; END $$;

CREATE CONSTRAINT TRIGGER c42f_membership_audit_required AFTER INSERT OR UPDATE ON competition_memberships DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION c42f_membership_audit_required();

-- 20261123_receipts_c42f; parent 20261123_membership_c42f
CREATE TABLE competition_draft_request_receipts (
    id VARCHAR NOT NULL,
    competition_id VARCHAR NOT NULL,
    user_id VARCHAR NOT NULL,
    key_sha256 VARCHAR(64) NOT NULL,
    request_sha256 VARCHAR(64) NOT NULL,
    state VARCHAR(16) NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL,
    completed_at TIMESTAMP WITH TIME ZONE,
    application_id VARCHAR,
    event_id VARCHAR,
    event_type VARCHAR(64),
    application_version INTEGER,
    response_snapshot JSONB,
    PRIMARY KEY (id),
    CONSTRAINT uq_cdr_contest_user_key UNIQUE (competition_id, user_id, key_sha256),
    CONSTRAINT fk_cdr_exact_owner FOREIGN KEY(application_id, user_id, competition_id) REFERENCES competition_applications (id, user_id, competition_id) ON DELETE RESTRICT,
    CONSTRAINT fk_cdr_audit_event FOREIGN KEY(event_id, application_id, event_type) REFERENCES competition_application_events (id, application_id, event_type) ON DELETE RESTRICT,
    CONSTRAINT ck_cdr_key_digest CHECK (key_sha256 ~ '^[a-f0-9]{64}$'),
    CONSTRAINT ck_cdr_request_digest CHECK (request_sha256 ~ '^[a-f0-9]{64}$'),
    CONSTRAINT ck_cdr_state CHECK (state IN ('reserved', 'completed')),
    CONSTRAINT ck_cdr_event_type CHECK (event_type IS NULL OR event_type IN ('draft_created', 'draft_updated')),
    CONSTRAINT ck_cdr_version CHECK (application_version IS NULL OR application_version >= 1),
    CONSTRAINT ck_cdr_evidence CHECK ((state = 'reserved' AND completed_at IS NULL AND application_id IS NULL AND event_id IS NULL AND event_type IS NULL AND application_version IS NULL AND response_snapshot IS NULL) OR (state = 'completed' AND completed_at IS NOT NULL AND application_id IS NOT NULL AND event_id IS NOT NULL AND event_type IS NOT NULL AND application_version IS NOT NULL AND response_snapshot IS NOT NULL)),
    FOREIGN KEY(competition_id) REFERENCES competitions (id) ON DELETE RESTRICT,
    FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE RESTRICT
);

ALTER TABLE competition_draft_request_receipts ADD CONSTRAINT ck_cdr_time CHECK (completed_at IS NULL OR completed_at>=created_at);

ALTER TABLE competition_draft_request_receipts ADD CONSTRAINT ck_cdr_snapshot CHECK (state<>'completed' OR (
jsonb_typeof(response_snapshot)='object' AND response_snapshot ?& ARRAY['id','competition_id','user_id','status','version','position','organization_name','municipality'] AND
(response_snapshot->>'id') IS NOT DISTINCT FROM application_id AND
(response_snapshot->>'competition_id') IS NOT DISTINCT FROM competition_id AND
(response_snapshot->>'user_id') IS NOT DISTINCT FROM user_id AND
(response_snapshot->>'status') IS NOT DISTINCT FROM 'draft' AND
jsonb_typeof(response_snapshot->'version')='number' AND
(response_snapshot->>'version') IS NOT DISTINCT FROM application_version::text));

CREATE FUNCTION c42f_receipt_completed() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
IF EXISTS (SELECT 1 FROM competition_draft_request_receipts WHERE id=NEW.id AND state<>'completed') THEN RAISE EXCEPTION 'cannot commit reserved draft receipt'; END IF; RETURN NULL; END $$;

CREATE CONSTRAINT TRIGGER c42f_receipt_completed AFTER INSERT OR UPDATE ON competition_draft_request_receipts DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION c42f_receipt_completed();

CREATE FUNCTION c42f_receipt_immutable() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
IF TG_OP='DELETE' OR OLD.state='completed' THEN RAISE EXCEPTION 'completed draft receipt is immutable'; END IF;
IF (NEW.id,NEW.competition_id,NEW.user_id,NEW.key_sha256,NEW.request_sha256,NEW.created_at) IS DISTINCT FROM (OLD.id,OLD.competition_id,OLD.user_id,OLD.key_sha256,OLD.request_sha256,OLD.created_at) THEN RAISE EXCEPTION 'receipt identity is immutable'; END IF; RETURN NEW; END $$;

CREATE TRIGGER c42f_receipt_immutable BEFORE UPDATE OR DELETE ON competition_draft_request_receipts FOR EACH ROW EXECUTE FUNCTION c42f_receipt_immutable();

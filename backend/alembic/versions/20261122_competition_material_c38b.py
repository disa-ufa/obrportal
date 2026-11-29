"""Source-only competition material contract. DATA_LOSS_RISK on downgrade.
Frozen PostgreSQL DDL; no upload policy, object, API or legal rules are seeded.
Other preexisting Alembic heads are deliberately not merged.
"""
from alembic import op
revision = "20261122_material_c38b"
down_revision = "20261122_consent_c36b"
branch_labels = None
depends_on = None

UPGRADE_SQL = (
    r"""ALTER TABLE competition_applications ADD CONSTRAINT uq_ca_id_competition UNIQUE (id, competition_id)""",
    r"""ALTER TABLE competition_application_events ADD CONSTRAINT uq_cae_submission_identity UNIQUE (id, application_id, event_type)""",
    r"""CREATE TABLE competition_materials (
	application_id VARCHAR NOT NULL,
	competition_id VARCHAR NOT NULL,
	slot_key VARCHAR(128) NOT NULL,
	material_type VARCHAR(64) NOT NULL,
	version INTEGER NOT NULL,
	current_version_id VARCHAR,
	current_version_status VARCHAR(32) DEFAULT 'ready' NOT NULL,
	id VARCHAR NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE NOT NULL,
	updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_cm_application UNIQUE (id, application_id, competition_id),
	CONSTRAINT uq_cm_slot UNIQUE (application_id, slot_key),
	CONSTRAINT fk_cm_application FOREIGN KEY(application_id, competition_id) REFERENCES competition_applications (id, competition_id) ON DELETE RESTRICT,
	CONSTRAINT ck_cm_version CHECK (version >= 1),
	CONSTRAINT ck_cm_identity CHECK (length(trim(slot_key)) > 0 AND length(trim(material_type)) > 0),
	CONSTRAINT ck_cm_current_ready CHECK (current_version_status = 'ready')
)""",
    r"""CREATE INDEX ix_competition_materials_application_id ON competition_materials (application_id)""",
    r"""CREATE INDEX ix_competition_materials_competition_id ON competition_materials (competition_id)""",
    r"""CREATE TABLE competition_material_versions (
	material_id VARCHAR NOT NULL,
	application_id VARCHAR NOT NULL,
	competition_id VARCHAR NOT NULL,
	version_number INTEGER NOT NULL,
	previous_version_id VARCHAR,
	previous_version_number INTEGER,
	operation_id VARCHAR(36) NOT NULL,
	technical_status VARCHAR(32) DEFAULT 'reserved' NOT NULL,
	original_filename VARCHAR(255) NOT NULL,
	storage_backend VARCHAR(64),
	storage_key VARCHAR(1024),
	size_bytes BIGINT,
	sha256 VARCHAR(64),
	declared_content_type VARCHAR(255),
	detected_content_type VARCHAR(255),
	uploaded_by_user_id VARCHAR NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE NOT NULL,
	ready_at TIMESTAMP WITH TIME ZONE,
	validation_result JSONB,
	id VARCHAR NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_cmv_number UNIQUE (material_id, version_number),
	CONSTRAINT uq_cmv_operation UNIQUE (operation_id),
	CONSTRAINT uq_cmv_storage_key UNIQUE (storage_key),
	CONSTRAINT uq_cmv_previous_target UNIQUE (id, material_id, version_number),
	CONSTRAINT uq_cmv_current_target UNIQUE (id, material_id, technical_status),
	CONSTRAINT uq_cmv_snapshot_target UNIQUE (id, material_id, application_id, technical_status),
	CONSTRAINT uq_cmv_audit_target UNIQUE (id, application_id),
	CONSTRAINT fk_cmv_material FOREIGN KEY(material_id, application_id, competition_id) REFERENCES competition_materials (id, application_id, competition_id) ON DELETE RESTRICT,
	CONSTRAINT fk_cmv_uploader_owner FOREIGN KEY(application_id, uploaded_by_user_id, competition_id) REFERENCES competition_applications (id, user_id, competition_id) ON DELETE RESTRICT,
	CONSTRAINT fk_cmv_previous FOREIGN KEY(previous_version_id, material_id, previous_version_number) REFERENCES competition_material_versions (id, material_id, version_number) ON DELETE RESTRICT,
	CONSTRAINT ck_cmv_number CHECK (version_number >= 1),
	CONSTRAINT ck_cmv_previous CHECK ((version_number = 1 AND previous_version_id IS NULL AND previous_version_number IS NULL) OR (version_number > 1 AND previous_version_id IS NOT NULL AND previous_version_number IS NOT NULL AND previous_version_number = version_number - 1)),
	CONSTRAINT ck_cmv_status CHECK (technical_status IN ('reserved','receiving','quarantined','ready','failed','rejected_security','commit_unknown')),
	CONSTRAINT ck_cmv_size CHECK (size_bytes IS NULL OR size_bytes > 0),
	CONSTRAINT ck_cmv_sha256 CHECK (sha256 IS NULL OR sha256 ~ '^[0-9a-f]{64}$'),
	CONSTRAINT ck_cmv_operation_name CHECK (length(trim(operation_id)) > 0 AND length(trim(original_filename)) > 0),
	CONSTRAINT ck_cmv_storage_identity CHECK ((storage_backend IS NULL AND storage_key IS NULL) OR (storage_backend IS NOT NULL AND storage_key IS NOT NULL AND length(trim(storage_backend)) > 0 AND length(storage_key) > 0 AND left(storage_key, 1) <> '/' AND position(chr(92) in storage_key) = 0 AND storage_key !~ '(^|/)\.\.(/|$)' AND storage_key !~ '[[:cntrl:]]')),
	CONSTRAINT ck_cmv_ready_time CHECK (technical_status = 'ready' OR ready_at IS NULL),
	CONSTRAINT ck_cmv_ready_evidence CHECK (technical_status <> 'ready' OR (storage_backend IS NOT NULL AND storage_key IS NOT NULL AND size_bytes IS NOT NULL AND sha256 IS NOT NULL AND detected_content_type IS NOT NULL AND length(trim(detected_content_type)) > 0 AND ready_at IS NOT NULL AND ready_at >= created_at AND validation_result IS NOT NULL AND jsonb_typeof(validation_result) = 'object' AND validation_result->>'decision' IS NOT NULL AND validation_result->>'decision' = 'passed')),
	FOREIGN KEY(uploaded_by_user_id) REFERENCES users (id) ON DELETE RESTRICT
)""",
    r"""CREATE INDEX ix_competition_material_versions_application_id ON competition_material_versions (application_id)""",
    r"""CREATE INDEX ix_competition_material_versions_material_id ON competition_material_versions (material_id)""",
    r"""CREATE TABLE competition_submission_materials (
	submission_event_id VARCHAR NOT NULL,
	material_version_id VARCHAR NOT NULL,
	application_id VARCHAR NOT NULL,
	material_id VARCHAR NOT NULL,
	submission_event_type VARCHAR(64) DEFAULT 'application_submitted' NOT NULL,
	version_status VARCHAR(32) DEFAULT 'ready' NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (submission_event_id, material_version_id),
	CONSTRAINT uq_csm_material UNIQUE (submission_event_id, material_id),
	CONSTRAINT fk_csm_submission FOREIGN KEY(submission_event_id, application_id, submission_event_type) REFERENCES competition_application_events (id, application_id, event_type) ON DELETE RESTRICT,
	CONSTRAINT fk_csm_ready_version FOREIGN KEY(material_version_id, material_id, application_id, version_status) REFERENCES competition_material_versions (id, material_id, application_id, technical_status) ON DELETE RESTRICT,
	CONSTRAINT ck_csm_discriminators CHECK (submission_event_type = 'application_submitted' AND version_status = 'ready')
)""",
    r"""CREATE INDEX ix_competition_submission_materials_application_id ON competition_submission_materials (application_id)""",
    r"""ALTER TABLE competition_application_events ADD COLUMN material_version_id VARCHAR""",
    r"""ALTER TABLE competition_application_events ADD COLUMN material_snapshot_state VARCHAR(16)""",
    r"""ALTER TABLE competition_application_events ADD COLUMN material_snapshot_sealed_at TIMESTAMP WITH TIME ZONE""",
    r"""ALTER TABLE competition_application_events ADD CONSTRAINT ck_cae_material_seal CHECK ((material_snapshot_state IS NULL AND material_snapshot_sealed_at IS NULL) OR (material_snapshot_state IS NOT NULL AND event_type = 'application_submitted' AND ((material_snapshot_state = 'building' AND material_snapshot_sealed_at IS NULL) OR (material_snapshot_state = 'sealed' AND material_snapshot_sealed_at IS NOT NULL))))""",
    r"""ALTER TABLE competition_application_events ADD CONSTRAINT ck_cae_material_subject CHECK (event_type NOT IN ('material_reserved','material_ready','material_replaced','material_rejected') OR material_version_id IS NOT NULL) NOT VALID""",
    r"""ALTER TABLE competition_application_events ADD CONSTRAINT fk_cae_material_version FOREIGN KEY(material_version_id, application_id) REFERENCES competition_material_versions (id, application_id) ON DELETE RESTRICT""",
    r"""ALTER TABLE competition_materials ADD CONSTRAINT fk_cm_current_ready FOREIGN KEY(current_version_id, id, current_version_status) REFERENCES competition_material_versions (id, material_id, technical_status) ON DELETE RESTRICT""",
    r"""CREATE FUNCTION c38b_guard_material() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP = 'DELETE' THEN RAISE EXCEPTION 'Material history cannot be deleted'; END IF;
 IF (NEW.id,NEW.application_id,NEW.competition_id,NEW.slot_key,NEW.material_type,NEW.created_at)
    IS DISTINCT FROM (OLD.id,OLD.application_id,OLD.competition_id,OLD.slot_key,OLD.material_type,OLD.created_at)
 THEN RAISE EXCEPTION 'Material identity is immutable'; END IF;
 IF NEW IS DISTINCT FROM OLD AND NEW.version <> OLD.version + 1 THEN
  RAISE EXCEPTION 'Material optimistic version must increment by one';
 END IF;
 RETURN NEW;
END $$""",
    r"""CREATE FUNCTION c38b_guard_version() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP = 'DELETE' THEN RAISE EXCEPTION 'Material version history cannot be deleted'; END IF;
 IF TG_OP = 'INSERT' THEN
  IF NEW.technical_status <> 'reserved' THEN RAISE EXCEPTION 'Version must start reserved'; END IF;
  RETURN NEW;
 END IF;
 IF OLD.technical_status = 'ready' AND NEW IS DISTINCT FROM OLD THEN
  RAISE EXCEPTION 'Ready version is immutable';
 END IF;
 IF (NEW.id,NEW.material_id,NEW.application_id,NEW.competition_id,NEW.version_number,
     NEW.previous_version_id,NEW.previous_version_number,NEW.operation_id,NEW.original_filename,
     NEW.declared_content_type,NEW.uploaded_by_user_id,NEW.created_at)
    IS DISTINCT FROM
    (OLD.id,OLD.material_id,OLD.application_id,OLD.competition_id,OLD.version_number,
     OLD.previous_version_id,OLD.previous_version_number,OLD.operation_id,OLD.original_filename,
     OLD.declared_content_type,OLD.uploaded_by_user_id,OLD.created_at)
 THEN RAISE EXCEPTION 'Version identity is immutable'; END IF;
 IF (OLD.storage_key IS NOT NULL AND NEW.storage_key IS DISTINCT FROM OLD.storage_key)
 OR (OLD.storage_backend IS NOT NULL AND NEW.storage_backend IS DISTINCT FROM OLD.storage_backend)
 OR (OLD.size_bytes IS NOT NULL AND NEW.size_bytes IS DISTINCT FROM OLD.size_bytes)
 OR (OLD.sha256 IS NOT NULL AND NEW.sha256 IS DISTINCT FROM OLD.sha256)
 OR (OLD.detected_content_type IS NOT NULL AND NEW.detected_content_type IS DISTINCT FROM OLD.detected_content_type)
 THEN RAISE EXCEPTION 'Recorded object identity cannot be overwritten'; END IF;
 IF NEW.technical_status IS DISTINCT FROM OLD.technical_status AND NOT (
    (OLD.technical_status = 'reserved' AND NEW.technical_status IN ('receiving','failed')) OR
    (OLD.technical_status = 'receiving' AND NEW.technical_status IN ('quarantined','failed','commit_unknown')) OR
    (OLD.technical_status = 'quarantined' AND NEW.technical_status IN ('ready','failed','rejected_security','commit_unknown')) OR
    (OLD.technical_status = 'commit_unknown' AND NEW.technical_status IN ('quarantined','failed'))
 ) THEN RAISE EXCEPTION 'Invalid material technical transition'; END IF;
 RETURN NEW;
END $$""",
    r"""CREATE FUNCTION c38b_guard_snapshot() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE snapshot_state text;
BEGIN
 IF TG_OP <> 'INSERT' THEN RAISE EXCEPTION 'Submission snapshot is immutable'; END IF;
 SELECT material_snapshot_state INTO snapshot_state FROM competition_application_events
 WHERE id = NEW.submission_event_id AND application_id = NEW.application_id
   AND event_type = 'application_submitted' FOR UPDATE;
 IF NOT FOUND OR snapshot_state IS DISTINCT FROM 'building' THEN
  RAISE EXCEPTION 'Snapshot insertion requires a building submission event';
 END IF;
 RETURN NEW;
END $$""",
    r"""CREATE FUNCTION c38b_guard_event() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP = 'INSERT' THEN
  IF NEW.event_type = 'application_submitted' AND NEW.material_snapshot_state IS DISTINCT FROM 'building' THEN
   RAISE EXCEPTION 'New submission must build and seal a snapshot in one transaction';
  END IF;
  RETURN NEW;
 END IF;
 IF TG_OP = 'DELETE' THEN
  IF OLD.event_type = 'application_submitted' OR OLD.material_version_id IS NOT NULL THEN
   RAISE EXCEPTION 'Material and submission audit history cannot be deleted';
  END IF;
  RETURN OLD;
 END IF;
 IF OLD.event_type = 'application_submitted' THEN
  IF OLD.material_snapshot_state IS DISTINCT FROM 'building' THEN
   IF NEW IS DISTINCT FROM OLD THEN RAISE EXCEPTION 'Historical submission is immutable'; END IF;
  ELSIF NEW IS DISTINCT FROM OLD THEN
   IF (to_jsonb(NEW) - ARRAY['material_snapshot_state','material_snapshot_sealed_at'])
      IS DISTINCT FROM (to_jsonb(OLD) - ARRAY['material_snapshot_state','material_snapshot_sealed_at'])
      OR NEW.material_snapshot_state IS DISTINCT FROM 'sealed'
      OR NEW.material_snapshot_sealed_at IS NULL
      OR NEW.material_snapshot_sealed_at < NEW.created_at
   THEN RAISE EXCEPTION 'Only one-way snapshot sealing is allowed'; END IF;
  END IF;
 ELSIF NEW.event_type = 'application_submitted' OR ((OLD.material_version_id IS NOT NULL OR NEW.material_version_id IS NOT NULL) AND NEW IS DISTINCT FROM OLD) THEN
  RAISE EXCEPTION 'Material audit identity is immutable';
 END IF;
 RETURN NEW;
END $$""",
    r"""CREATE FUNCTION c38b_require_sealed() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE snapshot_state text;
BEGIN
 IF NEW.event_type = 'application_submitted' THEN
  SELECT material_snapshot_state INTO snapshot_state FROM competition_application_events WHERE id = NEW.id;
  IF NOT FOUND OR snapshot_state IS DISTINCT FROM 'sealed' THEN
   RAISE EXCEPTION 'Submission snapshot must be sealed before commit';
  END IF;
 END IF;
 RETURN NULL;
END $$""",
    r"""CREATE TRIGGER c38b_material_history BEFORE UPDATE OR DELETE ON competition_materials FOR EACH ROW EXECUTE FUNCTION c38b_guard_material()""",
    r"""CREATE TRIGGER c38b_version_history BEFORE INSERT OR UPDATE OR DELETE ON competition_material_versions FOR EACH ROW EXECUTE FUNCTION c38b_guard_version()""",
    r"""CREATE TRIGGER c38b_snapshot_history BEFORE INSERT OR UPDATE OR DELETE ON competition_submission_materials FOR EACH ROW EXECUTE FUNCTION c38b_guard_snapshot()""",
    r"""CREATE TRIGGER c38b_event_history BEFORE INSERT OR UPDATE OR DELETE ON competition_application_events FOR EACH ROW EXECUTE FUNCTION c38b_guard_event()""",
    r"""CREATE CONSTRAINT TRIGGER c38b_snapshot_sealed AFTER INSERT OR UPDATE ON competition_application_events DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION c38b_require_sealed()""",
)

DOWNGRADE_SQL = (
    r"""DROP TRIGGER c38b_snapshot_sealed ON competition_application_events""",
    r"""DROP TRIGGER c38b_event_history ON competition_application_events""",
    r"""DROP TRIGGER c38b_snapshot_history ON competition_submission_materials""",
    r"""DROP TRIGGER c38b_version_history ON competition_material_versions""",
    r"""DROP TRIGGER c38b_material_history ON competition_materials""",
    r"""DROP FUNCTION c38b_require_sealed()""",
    r"""DROP FUNCTION c38b_guard_event()""",
    r"""DROP FUNCTION c38b_guard_snapshot()""",
    r"""DROP FUNCTION c38b_guard_version()""",
    r"""DROP FUNCTION c38b_guard_material()""",
    r"""ALTER TABLE competition_materials DROP CONSTRAINT fk_cm_current_ready""",
    r"""ALTER TABLE competition_application_events DROP CONSTRAINT fk_cae_material_version""",
    r"""ALTER TABLE competition_application_events DROP CONSTRAINT ck_cae_material_seal""",
    r"""ALTER TABLE competition_application_events DROP CONSTRAINT ck_cae_material_subject""",
    r"""DROP TABLE competition_submission_materials""",
    r"""DROP TABLE competition_material_versions""",
    r"""DROP TABLE competition_materials""",
    r"""ALTER TABLE competition_application_events DROP COLUMN material_snapshot_sealed_at""",
    r"""ALTER TABLE competition_application_events DROP COLUMN material_snapshot_state""",
    r"""ALTER TABLE competition_application_events DROP COLUMN material_version_id""",
    r"""ALTER TABLE competition_application_events DROP CONSTRAINT uq_cae_submission_identity""",
    r"""ALTER TABLE competition_applications DROP CONSTRAINT uq_ca_id_competition""",
)


def upgrade():
    for statement in UPGRADE_SQL:
        op.execute(statement)


def downgrade():
    # DATA_LOSS_RISK: removes all material/version/snapshot metadata and audit links.
    # Does not remove storage objects. Never a safe rollback after history exists.
    for statement in DOWNGRADE_SQL:
        op.execute(statement)

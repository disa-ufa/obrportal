"""Persistent receipts for external Mintrud registration.

Additive schema only. No historical receipt backfill.
Derive immutable number claims from existing registry records.
No fabricated registry submission attempts, batches or approvals.
No runtime grants are introduced by this migration.
"""

from alembic import op


revision = "20261125_mintrud_ext_receipt"
down_revision = "20261123_receipts_c42f"
branch_labels = None
depends_on = None


def upgrade():

    op.execute("""
        CREATE TABLE public.mintrud_external_registration_operations (
            operation_id varchar(36) PRIMARY KEY,

            protocol_id varchar(36) NOT NULL UNIQUE
                REFERENCES public.mintrud_knowledge_protocols(id)
                ON DELETE RESTRICT,

            actor_user_id varchar NOT NULL
                REFERENCES public.users(id)
                ON DELETE RESTRICT,

            external_set_id varchar(32) NOT NULL UNIQUE,

            registered_on date NOT NULL,
            recorded_at timestamptz NOT NULL,

            expected_snapshot_sha256 varchar(64) NOT NULL,
            evidence_sha256 varchar(64) NOT NULL,
            request_sha256 varchar(64) NOT NULL,

            request_json jsonb NOT NULL,
            evidence_manifest jsonb NOT NULL,

            record_count integer NOT NULL,

            audit_event_id varchar NOT NULL UNIQUE
                REFERENCES public.audit_events(id)
                ON DELETE RESTRICT,

            CONSTRAINT ck_mintrud_ext_op_set
                CHECK (
                    external_set_id ~ '^[1-9][0-9]{0,31}$'
                ),

            CONSTRAINT ck_mintrud_ext_op_hashes
                CHECK (
                    expected_snapshot_sha256 ~ '^[0-9a-f]{64}$'
                    AND evidence_sha256 ~ '^[0-9a-f]{64}$'
                    AND request_sha256 ~ '^[0-9a-f]{64}$'
                ),

            CONSTRAINT ck_mintrud_ext_op_count
                CHECK (record_count BETWEEN 1 AND 100),

            CONSTRAINT ck_mintrud_ext_op_json
                CHECK (
                    jsonb_typeof(request_json) = 'object'
                    AND jsonb_typeof(evidence_manifest) = 'object'
                )
        )
    """)

    op.execute("""
        CREATE TABLE public.mintrud_external_registration_records (
            obligation_id varchar(36) PRIMARY KEY
                REFERENCES public.registry_obligations(id)
                ON DELETE RESTRICT,

            operation_id varchar(36) NOT NULL
                REFERENCES public.mintrud_external_registration_operations(
                    operation_id
                )
                ON DELETE RESTRICT,

            member_id varchar(36) NOT NULL UNIQUE
                REFERENCES public.mintrud_knowledge_protocol_members(id)
                ON DELETE RESTRICT,

            enrollment_id varchar(36) NOT NULL UNIQUE
                REFERENCES public.enrollments(id)
                ON DELETE RESTRICT,

            external_id varchar(32) NOT NULL UNIQUE,

            previous_status varchar(32) NOT NULL,

            approval_preserved boolean NOT NULL,

            before_sha256 varchar(64) NOT NULL,
            after_sha256 varchar(64) NOT NULL,

            audit_event_id varchar NOT NULL UNIQUE
                REFERENCES public.audit_events(id)
                ON DELETE RESTRICT,

            CONSTRAINT ck_mintrud_ext_record_number
                CHECK (
                    external_id ~ '^[1-9][0-9]{0,31}$'
                ),

            CONSTRAINT ck_mintrud_ext_record_status
                CHECK (
                    previous_status IN (
                        'approved', 'pending_data', 'ready'
                    )
                    AND approval_preserved =
                        (previous_status = 'approved')
                ),

            CONSTRAINT ck_mintrud_ext_record_hashes
                CHECK (
                    before_sha256 ~ '^[0-9a-f]{64}$'
                    AND after_sha256 ~ '^[0-9a-f]{64}$'
                )
        )
    """)

    op.execute("""
        CREATE INDEX ix_mintrud_ext_records_operation
        ON public.mintrud_external_registration_records (
            operation_id
        )
    """)

    # Reject existing duplicates rather than silently repair data.
    # Keep FRDO and empty historical numbers outside this index.

    op.execute("""
        CREATE UNIQUE INDEX uq_mintrud_obligation_external_number
        ON public.registry_obligations (
            btrim(external_id)
        )
        WHERE registry = 'mintrud'
          AND external_id IS NOT NULL
          AND btrim(external_id) <> ''
    """)

    op.execute("""
        CREATE FUNCTION
            public.prevent_mintrud_external_receipt_mutation()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $body$
        BEGIN
            RAISE EXCEPTION
                'External registration receipt is append-only'
                USING ERRCODE = '55000';
        END;
        $body$
    """)

    op.execute("""
        CREATE TRIGGER trg_mintrud_ext_operations_immutable
        BEFORE UPDATE OR DELETE OR TRUNCATE
        ON public.mintrud_external_registration_operations
        FOR EACH STATEMENT
        EXECUTE FUNCTION
            public.prevent_mintrud_external_receipt_mutation()
    """)

    op.execute("""
        CREATE TRIGGER trg_mintrud_ext_records_immutable
        BEFORE UPDATE OR DELETE OR TRUNCATE
        ON public.mintrud_external_registration_records
        FOR EACH STATEMENT
        EXECUTE FUNCTION
            public.prevent_mintrud_external_receipt_mutation()
    """)


    # Validate the complete receipt at transaction end.
    # Both the parent and every child schedule the same check.

    op.execute(r"""
        CREATE FUNCTION public.check_mintrud_external_receipt()
        RETURNS trigger
        LANGUAGE plpgsql
        SET search_path = pg_catalog, public
        AS $body$
        DECLARE
            receipt public.mintrud_external_registration_operations%ROWTYPE;
            actual_count integer;
            member_count integer;
            audit_count integer;
            canonical_records jsonb;
            canonical_request jsonb;
        BEGIN
            SELECT *
            INTO STRICT receipt
            FROM public.mintrud_external_registration_operations
            WHERE operation_id = NEW.operation_id;

            SELECT count(*)
            INTO actual_count
            FROM public.mintrud_external_registration_records
            WHERE operation_id = receipt.operation_id;

            IF actual_count <> receipt.record_count THEN
                RAISE EXCEPTION
                    'External receipt record count mismatch'
                    USING ERRCODE = '23514';
            END IF;

            SELECT count(*)
            INTO member_count
            FROM public.mintrud_knowledge_protocol_members
            WHERE protocol_id = receipt.protocol_id;

            IF member_count <> receipt.record_count THEN
                RAISE EXCEPTION
                    'External receipt protocol scope mismatch'
                    USING ERRCODE = '23514';
            END IF;

            IF NOT EXISTS (
                SELECT 1
                FROM public.mintrud_knowledge_protocols p
                WHERE p.id = receipt.protocol_id
                  AND p.status = 'recorded'
                  AND p.signed_at IS NOT NULL
                  AND p.signed_on IS NOT NULL
                  AND p.recorded_snapshot_sha256 =
                      receipt.expected_snapshot_sha256
                  AND p.signed_source_sha256 =
                      receipt.expected_snapshot_sha256
                  AND receipt.registered_on >= p.protocol_date
            ) THEN
                RAISE EXCEPTION
                    'External receipt signed source mismatch'
                    USING ERRCODE = '23514';
            END IF;

            IF EXISTS (
                SELECT 1
                FROM public.mintrud_external_registration_records r
                WHERE r.operation_id = receipt.operation_id
                  AND NOT EXISTS (
                    SELECT 1
                    FROM public.mintrud_knowledge_protocol_members m
                    JOIN public.registry_obligations o
                      ON o.id = m.obligation_id
                    WHERE m.id = r.member_id
                      AND m.protocol_id = receipt.protocol_id
                      AND m.enrollment_id = r.enrollment_id
                      AND m.obligation_id = r.obligation_id
                      AND m.knowledge_check_result = 'satisfactory'
                      AND o.enrollment_id = r.enrollment_id
                      AND o.registry = 'mintrud'
                      AND o.status = 'accepted'
                      AND o.external_id = r.external_id
                      AND o.accepted_at = receipt.recorded_at
                      AND o.submitted_at IS NULL
                      AND o.approval_invalidated_at IS NULL
                      AND (
                        (
                            r.approval_preserved
                            AND o.approval_event_id IS NOT NULL
                            AND o.approval_fingerprint IS NOT NULL
                            AND o.approved_at IS NOT NULL
                        )
                        OR
                        (
                            NOT r.approval_preserved
                            AND o.approval_event_id IS NULL
                            AND o.approval_fingerprint IS NULL
                            AND o.approved_at IS NULL
                        )
                      )
                  )
            ) THEN
                RAISE EXCEPTION
                    'External receipt obligation identity mismatch'
                    USING ERRCODE = '23514';
            END IF;

            SELECT jsonb_agg(
                jsonb_build_object(
                    'member_id', r.member_id,
                    'enrollment_id', r.enrollment_id,
                    'obligation_id', r.obligation_id,
                    'external_id', r.external_id,
                    'expected_status', r.previous_status,
                    'expected_approval_event_id', o.approval_event_id,
                    'expected_approval_fingerprint', o.approval_fingerprint
                )
                ORDER BY r.obligation_id COLLATE "C"
            )
            INTO canonical_records
            FROM public.mintrud_external_registration_records r
            JOIN public.registry_obligations o
              ON o.id = r.obligation_id
            WHERE r.operation_id = receipt.operation_id;

            canonical_request := jsonb_build_object(
                'operation_id', receipt.operation_id,
                'actor_user_id', receipt.actor_user_id,
                'protocol_id', receipt.protocol_id,
                'expected_snapshot_sha256',
                    receipt.expected_snapshot_sha256,
                'external_set_id', receipt.external_set_id,
                'registered_on', receipt.registered_on,
                'evidence_sha256', receipt.evidence_sha256,
                'records', canonical_records
            );

            IF receipt.request_json
                IS DISTINCT FROM canonical_request THEN
                RAISE EXCEPTION
                    'External receipt request identity mismatch'
                    USING ERRCODE = '23514';
            END IF;

            IF NOT EXISTS (
                SELECT 1
                FROM public.audit_events a
                WHERE a.id = receipt.audit_event_id
                  AND a.actor_user_id = receipt.actor_user_id
                  AND a.action =
                      'admin.mintrud_external_registration_operation'
                  AND a.entity_type = 'mintrud_knowledge_protocol'
                  AND a.entity_id = receipt.protocol_id
                  AND a.payload::jsonb @> jsonb_build_object(
                    'operation_id', receipt.operation_id,
                    'registration_source', 'external_manual',
                    'external_set_id', receipt.external_set_id,
                    'registered_on', receipt.registered_on,
                    'record_count', receipt.record_count,
                    'evidence_sha256', receipt.evidence_sha256,
                    'evidence_manifest', receipt.evidence_manifest
                  )
                  AND (a.payload->>'recorded_at')::timestamptz =
                      receipt.recorded_at
            ) THEN
                RAISE EXCEPTION
                    'External registration operation audit mismatch'
                    USING ERRCODE = '23514';
            END IF;

            IF EXISTS (
                SELECT 1
                FROM public.mintrud_external_registration_records r
                WHERE r.operation_id = receipt.operation_id
                  AND NOT EXISTS (
                    SELECT 1
                    FROM public.audit_events a
                    WHERE a.id = r.audit_event_id
                      AND a.actor_user_id = receipt.actor_user_id
                      AND a.action =
                          'admin.mintrud_external_registration_recorded'
                      AND a.entity_type = 'registry_obligation'
                      AND a.entity_id = r.obligation_id
                      AND a.payload::jsonb @> jsonb_build_object(
                        'schema',
                            'obrportal.mintrud.external_registration.v1',
                        'registration_source', 'external_manual',
                        'operation_id', receipt.operation_id,
                        'protocol_id', receipt.protocol_id,
                        'external_set_id', receipt.external_set_id,
                        'registered_on', receipt.registered_on,
                        'member_id', r.member_id,
                        'enrollment_id', r.enrollment_id,
                        'obligation_id', r.obligation_id,
                        'external_id', r.external_id,
                        'previous_status', r.previous_status,
                        'target_status', 'accepted',
                        'approval_preserved', r.approval_preserved,
                        'evidence_sha256', receipt.evidence_sha256
                      )
                      AND (a.payload->>'recorded_at')::timestamptz =
                          receipt.recorded_at
                  )
            ) THEN
                RAISE EXCEPTION
                    'External registration record audit mismatch'
                    USING ERRCODE = '23514';
            END IF;

            SELECT count(*)
            INTO audit_count
            FROM public.audit_events a
            WHERE a.payload->>'operation_id' = receipt.operation_id
              AND a.action IN (
                'admin.mintrud_external_registration_operation',
                'admin.mintrud_external_registration_recorded'
              );

            IF audit_count <> receipt.record_count + 1 THEN
                RAISE EXCEPTION
                    'External receipt audit count mismatch'
                    USING ERRCODE = '23514';
            END IF;

            RETURN NULL;
        END;
        $body$
    """)

    op.execute("""
        CREATE CONSTRAINT TRIGGER trg_mintrud_ext_operation_complete
        AFTER INSERT
        ON public.mintrud_external_registration_operations
        DEFERRABLE INITIALLY DEFERRED
        FOR EACH ROW
        EXECUTE FUNCTION public.check_mintrud_external_receipt()
    """)

    op.execute("""
        CREATE CONSTRAINT TRIGGER trg_mintrud_ext_record_complete
        AFTER INSERT
        ON public.mintrud_external_registration_records
        DEFERRABLE INITIALLY DEFERRED
        FOR EACH ROW
        EXECUTE FUNCTION public.check_mintrud_external_receipt()
    """)

    op.execute(r"""
CREATE FUNCTION public.guard_mintrud_external_obligation()
RETURNS trigger
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = pg_catalog, public
AS $guard$
BEGIN

    IF OLD.registry <> 'mintrud' THEN

        IF TG_OP = 'DELETE' THEN
            RETURN OLD;
        END IF;

        RETURN NEW;

    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM public.mintrud_external_registration_records r
        WHERE r.obligation_id = OLD.id
    ) THEN

        IF TG_OP = 'DELETE' THEN
            RETURN OLD;
        END IF;

        RETURN NEW;

    END IF;

    IF TG_OP = 'DELETE' THEN

        RAISE EXCEPTION
            'External registered obligation is protected'
            USING ERRCODE = '55000';

    END IF;

    IF ROW(
        NEW.id,
        NEW.registry,
        NEW.enrollment_id,
        NEW.status,
        NEW.external_id,
        NEW.accepted_at,
        NEW.submitted_at,
        NEW.approved_by_user_id,
        NEW.approved_at,
        NEW.approval_snapshot_json::jsonb,
        NEW.approval_fingerprint,
        NEW.approval_event_id,
        NEW.approval_invalidated_at,
        NEW.approval_invalidation_reason,
        NEW.last_error
    ) IS DISTINCT FROM ROW(
        OLD.id,
        OLD.registry,
        OLD.enrollment_id,
        OLD.status,
        OLD.external_id,
        OLD.accepted_at,
        OLD.submitted_at,
        OLD.approved_by_user_id,
        OLD.approved_at,
        OLD.approval_snapshot_json::jsonb,
        OLD.approval_fingerprint,
        OLD.approval_event_id,
        OLD.approval_invalidated_at,
        OLD.approval_invalidation_reason,
        OLD.last_error
    ) THEN

        RAISE EXCEPTION
            'External registered obligation is protected'
            USING ERRCODE = '55000';

    END IF;

    RETURN NEW;
END;
$guard$
    """)

    op.execute(r"""
CREATE TRIGGER trg_mintrud_ext_obligation_protected
BEFORE UPDATE OR DELETE
ON public.registry_obligations
FOR EACH ROW
EXECUTE FUNCTION public.guard_mintrud_external_obligation()
    """)

    op.execute(r"""
CREATE FUNCTION public.guard_mintrud_external_history()
RETURNS trigger
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = pg_catalog, public
AS $guard$
DECLARE
    old_obligation text;
    new_obligation text;
BEGIN

    IF TG_OP IN ('UPDATE', 'DELETE') THEN
        old_obligation := OLD.obligation_id;
    END IF;

    IF TG_OP IN ('INSERT', 'UPDATE') THEN
        new_obligation := NEW.obligation_id;
    END IF;

    IF EXISTS (
        SELECT 1
        FROM public.registry_obligations o
        WHERE o.registry = 'mintrud'
          AND o.id IN (
              old_obligation,
              new_obligation
          )
    ) THEN

        IF EXISTS (
            SELECT 1
            FROM public.mintrud_external_registration_records r
            WHERE r.obligation_id IN (
                old_obligation,
                new_obligation
            )
        ) THEN

            RAISE EXCEPTION
                'External registered obligation history is protected'
                USING ERRCODE = '55000';

        END IF;

    END IF;

    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;

    RETURN NEW;
END;
$guard$
    """)

    op.execute(r"""
CREATE TRIGGER trg_mintrud_ext_attempt_protected
BEFORE INSERT OR UPDATE OR DELETE
ON public.registry_submission_attempts
FOR EACH ROW
EXECUTE FUNCTION public.guard_mintrud_external_history()
    """)

    op.execute(r"""
CREATE TRIGGER trg_mintrud_ext_batch_item_protected
BEFORE INSERT OR UPDATE OR DELETE
ON public.registry_submission_batch_items
FOR EACH ROW
EXECUTE FUNCTION public.guard_mintrud_external_history()
    """)

    # Qualified Number Claim R10.
    op.execute('LOCK TABLE\n    public.registry_obligations,\n    public.registry_submission_batches,\n    public.registry_submission_batch_items,\n    public.mintrud_external_registration_operations,\n    public.mintrud_external_registration_records\nIN SHARE ROW EXCLUSIVE MODE;')

    op.execute('\n\nCREATE TABLE public.mintrud_registration_number_claims (\n    namespace text COLLATE "C" NOT NULL,\n    claim_number text COLLATE "C" NOT NULL,\n    owner_kind text NOT NULL,\n    owner_id text NOT NULL,\n    enrollment_id text,\n\n    PRIMARY KEY (namespace, claim_number),\n\n    CHECK (claim_number <> \'\'),\n    CHECK (owner_id <> \'\'),\n\n    CHECK (\n        (\n            namespace = \'record\'\n            AND owner_kind = \'obligation\'\n            AND enrollment_id IS NOT NULL\n            AND enrollment_id <> \'\'\n        )\n        OR\n        (\n            namespace = \'set\'\n            AND owner_kind IN (\'batch\', \'operation\')\n            AND enrollment_id IS NULL\n        )\n    )\n);')

    op.execute('\n\nREVOKE ALL ON TABLE\n    public.mintrud_registration_number_claims\nFROM PUBLIC;')

    op.execute("\n\nCREATE FUNCTION public.protect_mintrud_number_claim()\nRETURNS trigger\nLANGUAGE plpgsql\nSECURITY INVOKER\nSET search_path = pg_catalog, pg_temp\nAS $body$\nBEGIN\n    IF TG_OP = 'INSERT' THEN\n        IF current_user <> (\n            SELECT pg_get_userbyid(relowner)\n            FROM pg_class\n            WHERE oid = TG_RELID\n        ) THEN\n            RAISE EXCEPTION\n                'Direct number claim insertion forbidden'\n                USING ERRCODE = '42501';\n        END IF;\n\n        RETURN NULL;\n    END IF;\n\n    RAISE EXCEPTION\n        'Number claim is append-only'\n        USING ERRCODE = '55000';\nEND;\n$body$;")

    op.execute('\n\nCREATE TRIGGER trg_mintrud_number_claim_immutable\nBEFORE INSERT OR UPDATE OR DELETE OR TRUNCATE\nON public.mintrud_registration_number_claims\nFOR EACH STATEMENT\nEXECUTE FUNCTION public.protect_mintrud_number_claim();')

    op.execute("\n\nCREATE FUNCTION public.claim_mintrud_registration_number(\n    p_namespace text,\n    p_number text,\n    p_owner_kind text,\n    p_owner_id text,\n    p_enrollment_id text\n)\nRETURNS void\nLANGUAGE plpgsql\nSECURITY INVOKER\nSET search_path = pg_catalog, pg_temp\nAS $body$\nDECLARE\n    normalized text;\n    existing_kind text;\n    existing_owner text;\n    existing_enrollment text;\nBEGIN\n    normalized := btrim(p_number);\n\n    IF normalized IS NULL OR normalized = '' THEN\n        RETURN;\n    END IF;\n\n    IF normalized ~ '^[0-9]+$' THEN\n        normalized := coalesce(\n            nullif(ltrim(normalized, '0'), ''),\n            '0'\n        );\n    END IF;\n\n    INSERT INTO public.mintrud_registration_number_claims (\n        namespace,\n        claim_number,\n        owner_kind,\n        owner_id,\n        enrollment_id\n    )\n    VALUES (\n        p_namespace,\n        normalized,\n        p_owner_kind,\n        p_owner_id,\n        p_enrollment_id\n    )\n    ON CONFLICT (namespace, claim_number)\n    DO NOTHING;\n\n    IF FOUND THEN\n        RETURN;\n    END IF;\n\n    SELECT\n        owner_kind,\n        owner_id,\n        enrollment_id\n    INTO STRICT\n        existing_kind,\n        existing_owner,\n        existing_enrollment\n    FROM public.mintrud_registration_number_claims\n    WHERE namespace = p_namespace\n      AND claim_number = normalized;\n\n    IF ROW(\n        existing_kind,\n        existing_owner,\n        existing_enrollment\n    ) IS DISTINCT FROM ROW(\n        p_owner_kind,\n        p_owner_id,\n        p_enrollment_id\n    ) THEN\n        RAISE EXCEPTION\n            'Mintrud number ownership conflict'\n            USING ERRCODE = '23505';\n    END IF;\nEND;\n$body$;")

    op.execute('\n\nREVOKE ALL ON FUNCTION\n    public.claim_mintrud_registration_number(\n        text, text, text, text, text\n    )\nFROM PUBLIC;')

    op.execute("\n\nCREATE FUNCTION public.route_mintrud_number_claim()\nRETURNS trigger\nLANGUAGE plpgsql\nSECURITY DEFINER\nSET search_path = pg_catalog, pg_temp\nAS $body$\nDECLARE\n    batch_registry text;\n    obligation_registry text;\n    obligation_enrollment text;\nBEGIN\n    IF TG_TABLE_SCHEMA <> 'public' THEN\n        RAISE EXCEPTION\n            'Unexpected number claim trigger schema'\n            USING ERRCODE = '42501';\n    END IF;\n\n    IF TG_TABLE_NAME = 'registry_obligations' THEN\n\n        IF TG_OP = 'UPDATE' THEN\n            IF (\n                OLD.registry = 'mintrud'\n                OR NEW.registry = 'mintrud'\n            ) AND ROW(\n                OLD.id,\n                OLD.registry,\n                OLD.enrollment_id\n            ) IS DISTINCT FROM ROW(\n                NEW.id,\n                NEW.registry,\n                NEW.enrollment_id\n            ) THEN\n                RAISE EXCEPTION\n                    'Mintrud obligation identity is immutable'\n                    USING ERRCODE = '55000';\n            END IF;\n        END IF;\n\n        IF NEW.registry = 'mintrud' THEN\n            PERFORM public.claim_mintrud_registration_number(\n                'record',\n                NEW.external_id,\n                'obligation',\n                NEW.id,\n                NEW.enrollment_id\n            );\n        END IF;\n\n    ELSIF TG_TABLE_NAME = 'registry_submission_batches' THEN\n\n        IF TG_OP = 'UPDATE' THEN\n            IF (\n                OLD.registry = 'mintrud'\n                OR NEW.registry = 'mintrud'\n            ) AND ROW(\n                OLD.id,\n                OLD.registry\n            ) IS DISTINCT FROM ROW(\n                NEW.id,\n                NEW.registry\n            ) THEN\n                RAISE EXCEPTION\n                    'Mintrud batch identity is immutable'\n                    USING ERRCODE = '55000';\n            END IF;\n        END IF;\n\n        IF NEW.registry = 'mintrud' THEN\n            PERFORM public.claim_mintrud_registration_number(\n                'set',\n                NEW.external_reference,\n                'batch',\n                NEW.id,\n                NULL\n            );\n        END IF;\n\n    ELSIF TG_TABLE_NAME = 'registry_submission_batch_items' THEN\n\n        IF NEW.external_id IS NULL\n            OR btrim(NEW.external_id) = '' THEN\n            RETURN NEW;\n        END IF;\n\n        SELECT registry\n        INTO STRICT batch_registry\n        FROM public.registry_submission_batches\n        WHERE id = NEW.batch_id;\n\n        SELECT registry, enrollment_id\n        INTO STRICT\n            obligation_registry,\n            obligation_enrollment\n        FROM public.registry_obligations\n        WHERE id = NEW.obligation_id;\n\n        IF batch_registry = 'mintrud'\n            OR obligation_registry = 'mintrud' THEN\n\n            IF batch_registry IS DISTINCT FROM\n                obligation_registry THEN\n                RAISE EXCEPTION\n                    'Mintrud batch registry mismatch'\n                    USING ERRCODE = '23514';\n            END IF;\n\n            PERFORM public.claim_mintrud_registration_number(\n                'record',\n                NEW.external_id,\n                'obligation',\n                NEW.obligation_id,\n                obligation_enrollment\n            );\n        END IF;\n\n    ELSIF TG_TABLE_NAME =\n        'mintrud_external_registration_records' THEN\n\n        SELECT registry, enrollment_id\n        INTO STRICT\n            obligation_registry,\n            obligation_enrollment\n        FROM public.registry_obligations\n        WHERE id = NEW.obligation_id;\n\n        IF obligation_registry <> 'mintrud'\n            OR obligation_enrollment IS DISTINCT FROM\n                NEW.enrollment_id THEN\n            RAISE EXCEPTION\n                'External number owner identity mismatch'\n                USING ERRCODE = '23514';\n        END IF;\n\n        PERFORM public.claim_mintrud_registration_number(\n            'record',\n            NEW.external_id,\n            'obligation',\n            NEW.obligation_id,\n            NEW.enrollment_id\n        );\n\n    ELSIF TG_TABLE_NAME =\n        'mintrud_external_registration_operations' THEN\n\n        PERFORM public.claim_mintrud_registration_number(\n            'set',\n            NEW.external_set_id,\n            'operation',\n            NEW.operation_id,\n            NULL\n        );\n\n    ELSE\n        RAISE EXCEPTION\n            'Unexpected number claim trigger relation'\n            USING ERRCODE = '42501';\n    END IF;\n\n    RETURN NEW;\nEND;\n$body$;")

    op.execute('\n\nREVOKE ALL ON FUNCTION\n    public.route_mintrud_number_claim()\nFROM PUBLIC;')

    op.execute("\n\n-- Refuse inconsistent historical ownership.\n\nDO $body$\nBEGIN\n    IF EXISTS (\n        SELECT 1\n        FROM public.registry_submission_batch_items i\n        JOIN public.registry_submission_batches b\n          ON b.id = i.batch_id\n        JOIN public.registry_obligations o\n          ON o.id = i.obligation_id\n        WHERE i.external_id IS NOT NULL\n          AND btrim(i.external_id) <> ''\n          AND (\n              b.registry = 'mintrud'\n              OR o.registry = 'mintrud'\n          )\n          AND b.registry IS DISTINCT FROM o.registry\n    ) THEN\n        RAISE EXCEPTION\n            'Historical Mintrud registry mismatch'\n            USING ERRCODE = '23514';\n    END IF;\nEND;\n$body$;")

    op.execute("\n\n-- Derive historical claims, without rewriting source rows.\n\nDO $body$\nDECLARE\n    item record;\nBEGIN\n    FOR item IN\n        SELECT\n            'record'::text AS ns,\n            o.external_id::text AS num,\n            'obligation'::text AS kind,\n            o.id::text AS owner,\n            o.enrollment_id::text AS enrollment\n        FROM public.registry_obligations o\n        WHERE o.registry = 'mintrud'\n\n        UNION ALL\n\n        SELECT\n            'record',\n            i.external_id,\n            'obligation',\n            o.id,\n            o.enrollment_id\n        FROM public.registry_submission_batch_items i\n        JOIN public.registry_submission_batches b\n          ON b.id = i.batch_id\n        JOIN public.registry_obligations o\n          ON o.id = i.obligation_id\n        WHERE b.registry = 'mintrud'\n          AND o.registry = 'mintrud'\n\n        UNION ALL\n\n        SELECT\n            'set',\n            b.external_reference,\n            'batch',\n            b.id,\n            NULL::text\n        FROM public.registry_submission_batches b\n        WHERE b.registry = 'mintrud'\n\n        UNION ALL\n\n        SELECT\n            'record',\n            r.external_id,\n            'obligation',\n            r.obligation_id,\n            r.enrollment_id\n        FROM public.mintrud_external_registration_records r\n\n        UNION ALL\n\n        SELECT\n            'set',\n            p.external_set_id,\n            'operation',\n            p.operation_id,\n            NULL::text\n        FROM public.mintrud_external_registration_operations p\n\n    LOOP\n        PERFORM public.claim_mintrud_registration_number(\n            item.ns,\n            item.num,\n            item.kind,\n            item.owner,\n            item.enrollment\n        );\n    END LOOP;\nEND;\n$body$;")

    op.execute('\n\nCREATE TRIGGER trg_mintrud_claim_obligation\nAFTER INSERT OR UPDATE\nON public.registry_obligations\nFOR EACH ROW\nEXECUTE FUNCTION public.route_mintrud_number_claim();')

    op.execute('\n\nCREATE TRIGGER trg_mintrud_claim_batch\nAFTER INSERT OR UPDATE\nON public.registry_submission_batches\nFOR EACH ROW\nEXECUTE FUNCTION public.route_mintrud_number_claim();')

    op.execute('\n\nCREATE TRIGGER trg_mintrud_claim_batch_item\nAFTER INSERT OR UPDATE\nON public.registry_submission_batch_items\nFOR EACH ROW\nEXECUTE FUNCTION public.route_mintrud_number_claim();')

    op.execute('\n\nCREATE TRIGGER trg_mintrud_claim_external_record\nAFTER INSERT\nON public.mintrud_external_registration_records\nFOR EACH ROW\nEXECUTE FUNCTION public.route_mintrud_number_claim();')

    op.execute('\n\nCREATE TRIGGER trg_mintrud_claim_external_operation\nAFTER INSERT\nON public.mintrud_external_registration_operations\nFOR EACH ROW\nEXECUTE FUNCTION public.route_mintrud_number_claim();')

    op.execute('\nLOCK TABLE public.registry_submission_attempts\nIN SHARE ROW EXCLUSIVE MODE;\n')

    op.execute('\nCREATE TABLE public.mintrud_external_history_fences (\n    obligation_id text COLLATE "C" PRIMARY KEY,\n\n    CONSTRAINT ck_mintrud_history_fence_id\n        CHECK (length(btrim(obligation_id)) > 0)\n);\n')

    op.execute('\nREVOKE ALL ON TABLE\n    public.mintrud_external_history_fences\nFROM PUBLIC;\n')

    op.execute('\nCREATE FUNCTION public.guard_mintrud_history_fence()\nRETURNS trigger\nLANGUAGE plpgsql\nVOLATILE\nSECURITY DEFINER\nSET search_path = pg_catalog, pg_temp\nAS $fence$\nDECLARE\n    v_ids text[];\n    v_id text;\n    v_registry text;\n    v_receipt boolean;\nBEGIN\n    IF TG_TABLE_SCHEMA <> \'public\' THEN\n        RAISE EXCEPTION\n            \'Invalid history fence trigger schema\'\n            USING ERRCODE = \'42501\';\n    END IF;\n\n    v_receipt := (\n        TG_TABLE_NAME =\n            \'mintrud_external_registration_records\'\n    );\n\n    IF v_receipt THEN\n\n        IF TG_OP <> \'INSERT\' THEN\n            RAISE EXCEPTION\n                \'Invalid receipt fence operation\'\n                USING ERRCODE = \'42501\';\n        END IF;\n\n        v_ids := ARRAY[NEW.obligation_id::text];\n\n    ELSIF TG_TABLE_NAME IN (\n        \'registry_submission_attempts\',\n        \'registry_submission_batch_items\'\n    ) THEN\n\n        IF TG_OP = \'INSERT\' THEN\n\n            v_ids := ARRAY[\n                NEW.obligation_id::text\n            ];\n\n        ELSIF TG_OP = \'UPDATE\' THEN\n\n            v_ids := ARRAY[\n                OLD.obligation_id::text,\n                NEW.obligation_id::text\n            ];\n\n        ELSIF TG_OP = \'DELETE\' THEN\n\n            v_ids := ARRAY[\n                OLD.obligation_id::text\n            ];\n\n        ELSE\n            RAISE EXCEPTION\n                \'Invalid history fence operation\'\n                USING ERRCODE = \'42501\';\n        END IF;\n\n    ELSE\n\n        RAISE EXCEPTION\n            \'Invalid history fence trigger table\'\n            USING ERRCODE = \'42501\';\n\n    END IF;\n\n    -- Stable order when a history item changes owner.\n\n    FOR v_id IN\n\n        SELECT DISTINCT x COLLATE "C"\n        FROM unnest(v_ids) AS u(x)\n        WHERE x IS NOT NULL\n        ORDER BY 1\n\n    LOOP\n\n        SELECT o.registry::text\n        INTO v_registry\n        FROM public.registry_obligations o\n        WHERE o.id::text = v_id;\n\n        IF v_registry IS NULL THEN\n\n            IF TG_OP = \'DELETE\' THEN\n                CONTINUE;\n            END IF;\n\n            RAISE EXCEPTION\n                \'History fence obligation missing\'\n                USING ERRCODE = \'23503\';\n\n        END IF;\n\n        IF v_registry <> \'mintrud\' THEN\n\n            IF v_receipt THEN\n                RAISE EXCEPTION\n                    \'History fence receipt registry mismatch\'\n                    USING ERRCODE = \'23514\';\n            END IF;\n\n            CONTINUE;\n\n        END IF;\n\n        -- The write conflict on this row serializes\n        -- receipt and legacy-history operations.\n        --\n        -- DO UPDATE is intentional: it produces\n        -- a transactional row version rather than\n        -- relying only on a read or advisory lock.\n\n        INSERT INTO public.mintrud_external_history_fences\n            (obligation_id)\n\n        VALUES (v_id)\n\n        ON CONFLICT (obligation_id)\n\n        DO UPDATE SET\n            obligation_id = EXCLUDED.obligation_id;\n\n        -- A separate query after acquiring the\n        -- fence observes committed data at READ COMMITTED.\n\n        IF v_receipt THEN\n\n            IF EXISTS (\n                SELECT 1\n                FROM public.registry_submission_attempts a\n                WHERE a.obligation_id::text = v_id\n            ) OR EXISTS (\n                SELECT 1\n                FROM public.registry_submission_batch_items i\n                WHERE i.obligation_id::text = v_id\n            ) THEN\n\n                RAISE EXCEPTION\n                    \'External registration conflicts with existing submission history\'\n                    USING ERRCODE = \'55000\';\n\n            END IF;\n\n        ELSE\n\n            IF EXISTS (\n                SELECT 1\n                FROM public.mintrud_external_registration_records r\n                WHERE r.obligation_id::text = v_id\n            ) THEN\n\n                RAISE EXCEPTION\n                    \'External registered obligation history is protected\'\n                    USING ERRCODE = \'55000\';\n\n            END IF;\n\n        END IF;\n\n    END LOOP;\n\n    -- AFTER row trigger: returned value is ignored.\n\n    RETURN NULL;\nEND;\n$fence$;\n')

    op.execute('\nREVOKE ALL ON FUNCTION\n    public.guard_mintrud_history_fence()\nFROM PUBLIC;\n')

    op.execute('\nCREATE TRIGGER trg_mintrud_history_fence_attempt\n\nAFTER INSERT OR UPDATE OR DELETE\nON public.registry_submission_attempts\n\nFOR EACH ROW\n\nEXECUTE FUNCTION\n    public.guard_mintrud_history_fence();\n')

    op.execute('\nCREATE TRIGGER trg_mintrud_history_fence_item\n\nAFTER INSERT OR UPDATE OR DELETE\nON public.registry_submission_batch_items\n\nFOR EACH ROW\n\nEXECUTE FUNCTION\n    public.guard_mintrud_history_fence();\n')

    op.execute('\nCREATE TRIGGER trg_mintrud_history_fence_receipt\n\nAFTER INSERT\nON public.mintrud_external_registration_records\n\nFOR EACH ROW\n\nEXECUTE FUNCTION\n    public.guard_mintrud_history_fence();\n')



def downgrade():

    # Preserve all historical number claims.
    op.execute('\nLOCK TABLE\n    public.registry_obligations,\n    public.registry_submission_batches,\n    public.registry_submission_batch_items,\n    public.mintrud_external_registration_operations,\n    public.mintrud_external_registration_records,\n    public.mintrud_registration_number_claims\nIN ACCESS EXCLUSIVE MODE;')

    op.execute("\n\nDO $guard$\nBEGIN\n    IF EXISTS (\n        SELECT 1\n        FROM public.mintrud_registration_number_claims\n    ) THEN\n        RAISE EXCEPTION\n            'Mintrud number claims exist; downgrade forbidden'\n            USING ERRCODE = '55000';\n    END IF;\nEND;\n$guard$;")

    op.execute('\nLOCK TABLE public.registry_submission_attempts\nIN ACCESS EXCLUSIVE MODE;\n')

    op.execute('\nDROP TRIGGER trg_mintrud_history_fence_receipt\nON public.mintrud_external_registration_records\nRESTRICT;\n')

    op.execute('\nDROP TRIGGER trg_mintrud_history_fence_item\nON public.registry_submission_batch_items\nRESTRICT;\n')

    op.execute('\nDROP TRIGGER trg_mintrud_history_fence_attempt\nON public.registry_submission_attempts\nRESTRICT;\n')

    op.execute('\nDROP FUNCTION public.guard_mintrud_history_fence()\nRESTRICT;\n')

    op.execute('\nDROP TABLE public.mintrud_external_history_fences\nRESTRICT;\n')


    op.execute('\n\nDROP TRIGGER trg_mintrud_claim_external_operation\nON public.mintrud_external_registration_operations RESTRICT;')

    op.execute('\n\nDROP TRIGGER trg_mintrud_claim_external_record\nON public.mintrud_external_registration_records RESTRICT;')

    op.execute('\n\nDROP TRIGGER trg_mintrud_claim_batch_item\nON public.registry_submission_batch_items RESTRICT;')

    op.execute('\n\nDROP TRIGGER trg_mintrud_claim_batch\nON public.registry_submission_batches RESTRICT;')

    op.execute('\n\nDROP TRIGGER trg_mintrud_claim_obligation\nON public.registry_obligations RESTRICT;')

    op.execute('\n\nDROP FUNCTION public.route_mintrud_number_claim()\nRESTRICT;')

    op.execute('\n\nDROP FUNCTION public.claim_mintrud_registration_number(\n    text, text, text, text, text\n)\nRESTRICT;')

    op.execute('\n\nDROP TABLE public.mintrud_registration_number_claims\nRESTRICT;')

    op.execute('\n\nDROP FUNCTION public.protect_mintrud_number_claim()\nRESTRICT;')


    # Never destroy a recorded external registration receipt.
    # The table locks prevent a concurrent INSERT after the check.

    op.execute("""
        LOCK TABLE
            public.mintrud_external_registration_operations,
            public.mintrud_external_registration_records
        IN ACCESS EXCLUSIVE MODE
    """)

    op.execute("""
        DO $body$
        BEGIN
            IF EXISTS (
                SELECT 1
                FROM public.mintrud_external_registration_operations
            ) OR EXISTS (
                SELECT 1
                FROM public.mintrud_external_registration_records
            ) THEN
                RAISE EXCEPTION
                    'External registration receipts exist; downgrade forbidden';
            END IF;
        END;
        $body$
    """)

    op.execute(r"""
DROP TRIGGER trg_mintrud_ext_batch_item_protected ON public.registry_submission_batch_items
    """)

    op.execute(r"""
DROP TRIGGER trg_mintrud_ext_attempt_protected ON public.registry_submission_attempts
    """)

    op.execute(r"""
DROP TRIGGER trg_mintrud_ext_obligation_protected ON public.registry_obligations
    """)

    op.execute(r"""
DROP FUNCTION public.guard_mintrud_external_history()
    """)

    op.execute(r"""
DROP FUNCTION public.guard_mintrud_external_obligation()
    """)

    op.execute("""
        DROP TABLE public.mintrud_external_registration_records
    """)

    op.execute("""
        DROP TABLE public.mintrud_external_registration_operations
    """)

    op.execute("""
        DROP FUNCTION
            public.prevent_mintrud_external_receipt_mutation()
    """)

    op.execute("""
        DROP INDEX public.uq_mintrud_obligation_external_number
    """)

    op.execute("""
        DROP FUNCTION public.check_mintrud_external_receipt()
    """)

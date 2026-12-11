
-- Administrative candidate. No persistent database function is installed.
-- Execute only inside an explicitly controlled transaction.

CREATE TEMP TABLE obr_publication_session_guard (
    id integer
);

CREATE FUNCTION pg_temp.publish_documents(
    p_competition_id text,
    p_actor_id text,
    p_expected_version integer,
    p_key text,
    p_marker_sha256 text,
    p_documents jsonb
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = pg_catalog, pg_temp
AS $publication$
DECLARE
    v_competition record;
    v_workspace record;
    v_contract record;
    v_previous record;

    v_kind text;
    v_field text;
    v_doc jsonb;
    v_table text;
    v_revision text;

    v_content bytea;
    v_text text;
    v_sha text;
    v_effective timestamptz;
    v_now timestamptz;

    v_request_sha text;
    v_revisions jsonb := '{}'::jsonb;
    v_before jsonb;
    v_response jsonb;
BEGIN
    IF p_key IS NULL
       OR p_key !~ '^[A-Za-z0-9._:-]{16,128}$'
    THEN
        RAISE EXCEPTION 'INVALID_IDEMPOTENCY_KEY';
    END IF;

    PERFORM pg_advisory_xact_lock(
        hashtext('obrportal.competition.full-local-v1')
    );

    SELECT *
    INTO v_contract
    FROM public.competition_runtime_contract
    WHERE id=1
    FOR SHARE;

    IF NOT FOUND
       OR v_contract.profile <> 'full-operational-v1'
       OR v_contract.database_name <> current_database()
       OR p_marker_sha256 IS NULL
       OR v_contract.marker_sha256 <> p_marker_sha256
    THEN
        RAISE EXCEPTION 'RUNTIME_PROFILE_MISMATCH';
    END IF;

    SELECT *
    INTO v_competition
    FROM public.competitions
    WHERE id=p_competition_id
      AND slug='distant-teacher'
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'COMPETITION_NOT_FOUND';
    END IF;

    SELECT *
    INTO v_workspace
    FROM public.competition_workspace_settings
    WHERE competition_id=p_competition_id
    FOR UPDATE;

    IF NOT FOUND OR v_workspace.synthetic IS NOT FALSE THEN
        RAISE EXCEPTION 'OPERATIONAL_WORKSPACE_REQUIRED';
    END IF;

    IF v_competition.status <> 'draft'
       OR v_workspace.published_results IS NOT NULL
    THEN
        RAISE EXCEPTION 'DRAFT_WORKSPACE_REQUIRED';
    END IF;

    -- Reuse the existing scoped committee authorization contract.
    PERFORM 1
    FROM public.competition_memberships m
    JOIN public.user_roles ur
      ON ur.user_id=m.user_id
     AND ur.organization_id IS NULL
    JOIN public.roles r
      ON r.id=ur.role_id
     AND r.code=m.role_code
    JOIN public.users u
      ON u.id=m.user_id
    WHERE m.competition_id=p_competition_id
      AND m.user_id=p_actor_id
      AND m.role_code='competition_committee'
      AND m.state='approved'
      AND m.verified_by_user_id IS NOT NULL
      AND m.verified_by_user_id<>m.user_id
      AND m.verified_at<=clock_timestamp()
      AND m.revoked_at IS NULL
      AND u.is_active
      AND u.is_email_verified
    FOR SHARE OF m,ur,r,u;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'COMMITTEE_AUTHORIZATION_REQUIRED';
    END IF;

    IF jsonb_typeof(p_documents) IS DISTINCT FROM 'object'
    THEN
        RAISE EXCEPTION 'INVALID_DOCUMENT_PACKAGE';
    END IF;

    IF NOT (
        p_documents ?& ARRAY[
            'rules',
            'registration_consent',
            'material_consent'
        ]
    ) OR (
        SELECT count(*) FROM jsonb_object_keys(p_documents)
    ) <> 3
    THEN
        RAISE EXCEPTION 'INCOMPLETE_DOCUMENT_PACKAGE';
    END IF;

    v_request_sha := encode(
        sha256(
            convert_to(
                jsonb_build_object(
                    'expected_version',p_expected_version,
                    'documents',p_documents
                )::text,
                'UTF8'
            )
        ),
        'hex'
    );

    SELECT kind,request_sha256,response
    INTO v_previous
    FROM public.competition_workflow_events
    WHERE competition_id=p_competition_id
      AND actor_user_id=p_actor_id
      AND idempotency_key=p_key;

    IF FOUND THEN
        IF v_previous.kind <> 'publish_approved_documents'
           OR v_previous.request_sha256 <> v_request_sha
        THEN
            RAISE EXCEPTION 'IDEMPOTENCY_CONFLICT';
        END IF;

        RETURN v_previous.response;
    END IF;

    IF p_expected_version IS NULL
       OR v_workspace.version <> p_expected_version
    THEN
        RAISE EXCEPTION 'WORKSPACE_VERSION_CONFLICT';
    END IF;

    v_now := clock_timestamp();

    v_before := jsonb_build_object(
        'rules',v_competition.active_rules_revision_id,
        'registration_consent',
            v_competition.active_registration_consent_revision_id,
        'material_consent',
            v_competition.active_consent_revision_id,
        'version',v_workspace.version
    );

    FOREACH v_kind IN ARRAY ARRAY[
        'rules',
        'registration_consent',
        'material_consent'
    ]
    LOOP
        v_doc := p_documents->v_kind;

        IF jsonb_typeof(v_doc) IS DISTINCT FROM 'object'
        THEN
            RAISE EXCEPTION 'INVALID_DOCUMENT';
        END IF;

        FOREACH v_field IN ARRAY ARRAY[
            'document_id',
            'version',
            'approval_document_id',
            'approval_details',
            'effective_at',
            'content_base64'
        ]
        LOOP
            IF jsonb_typeof(v_doc->v_field)
                   IS DISTINCT FROM 'string'
               OR btrim(v_doc->>v_field)=''
            THEN
                RAISE EXCEPTION 'REQUIRED_DOCUMENT_FIELD';
            END IF;
        END LOOP;

        IF (
            SELECT count(*) FROM jsonb_object_keys(v_doc)
        ) <> 6
        THEN
            RAISE EXCEPTION 'UNEXPECTED_DOCUMENT_FIELD';
        END IF;

        IF lower(btrim(v_doc->>'document_id'))
               = 'local-demo-only'
           OR lower(btrim(v_doc->>'approval_document_id'))
               = 'local-demo-not-legal'
           OR lower(btrim(v_doc->>'approval_details'))
               LIKE 'local test only:%'
           OR lower(btrim(v_doc->>'approval_details'))
               = 'synthetic local demonstration only'
        THEN
            RAISE EXCEPTION 'DEMONSTRATION_DOCUMENT_REFUSED';
        END IF;

        IF (v_doc->>'effective_at')
            !~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}T.*(Z|[+-][0-9]{2}:[0-9]{2})$'
        THEN
            RAISE EXCEPTION 'EXPLICIT_TIMEZONE_REQUIRED';
        END IF;

        v_effective := (v_doc->>'effective_at')::timestamptz;

        IF NOT isfinite(v_effective) OR v_effective>v_now THEN
            RAISE EXCEPTION 'DOCUMENT_NOT_EFFECTIVE';
        END IF;

        v_content := decode(v_doc->>'content_base64','base64');

        IF octet_length(v_content)<1
           OR octet_length(v_content)>
              CASE
                  WHEN v_kind='rules' THEN 262144
                  ELSE 262144
              END
        THEN
            RAISE EXCEPTION 'DOCUMENT_SIZE_INVALID';
        END IF;

        v_text := convert_from(v_content,'UTF8');

        IF regexp_replace(
            ltrim(v_text,chr(65279)),
            '[[:space:]]',
            '',
            'g'
        )=''
        THEN
            RAISE EXCEPTION 'EMPTY_DOCUMENT';
        END IF;

        IF lower(
            regexp_replace(
                ltrim(v_text,chr(65279)),
                '^[[:space:]]+',
                ''
            )
        ) LIKE lower(
            U&'\0420\0410\0411\041E\0427\0410\042F \0422\0415\0421\0422\041E\0412\0410\042F \0420\0415\0414\0410\041A\0426\0418\042F'
        ) || '%'
        THEN
            RAISE EXCEPTION 'TEST_DOCUMENT_REFUSED';
        END IF;

        v_sha := encode(sha256(v_content),'hex');

        v_revision := gen_random_uuid()::text;

        v_table := CASE
            WHEN v_kind='rules'
            THEN 'competition_rules_revisions'
            ELSE 'competition_consent_revisions'
        END;

        EXECUTE format(
            'INSERT INTO public.%I (
                id,competition_id,document_id,version,
                content_type,content,content_sha256,
                effective_at,approval_document_id,
                approval_details,registered_by_user_id,
                registered_at,publication_mode
            ) VALUES (
                $1,$2,$3,$4,''text/plain'',$5,$6,
                $7,$8,$9,$10,$11,''approved''
            )',
            v_table
        )
        USING
            v_revision,
            p_competition_id,
            v_doc->>'document_id',
            v_doc->>'version',
            v_content,
            v_sha,
            v_effective,
            v_doc->>'approval_document_id',
            v_doc->>'approval_details',
            p_actor_id,
            v_now;

        v_revisions := v_revisions || jsonb_build_object(
            v_kind,
            jsonb_build_object(
                'revision_id',v_revision,
                'sha256',v_sha
            )
        );
    END LOOP;

    UPDATE public.competitions
    SET
        active_rules_revision_id=
            v_revisions#>>'{rules,revision_id}',
        active_registration_consent_revision_id=
            v_revisions#>>'{registration_consent,revision_id}',
        active_consent_revision_id=
            v_revisions#>>'{material_consent,revision_id}',
        updated_at=v_now
    WHERE id=p_competition_id;

    UPDATE public.competition_workspace_settings
    SET version=version+1,
        updated_at=v_now
    WHERE competition_id=p_competition_id;

    v_response := jsonb_build_object(
        'published',true,
        'status','draft',
        'registration_opened',false,
        'version',p_expected_version+1,
        'revisions',v_revisions
    );

    INSERT INTO public.competition_workflow_events (
        id,competition_id,actor_user_id,kind,
        subject_id,occurred_at,before_snapshot,
        after_snapshot,response,idempotency_key,
        request_sha256
    )
    VALUES (
        gen_random_uuid()::text,
        p_competition_id,
        p_actor_id,
        'publish_approved_documents',
        p_competition_id,
        v_now,
        v_before,
        v_response,
        v_response,
        p_key,
        v_request_sha
    );

    RETURN v_response;
END;
$publication$;

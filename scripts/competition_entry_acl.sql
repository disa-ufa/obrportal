-- OBRPORTAL: read-only Entry Status runtime ACL.
-- Required psql variables:
-- entry_db, entry_login, entry_api_role, entry_owner.
-- entry_mode: verify (default), rehearse, apply.
-- Never creates a competition, grants membership,
-- enables application writes, or runs migrations.

\set ON_ERROR_STOP on

\if :{?entry_mode}
\else
    \set entry_mode verify
\endif

SELECT
    :'entry_mode' IN ('rehearse','apply') AS entry_mutate,
    :'entry_mode' = 'apply' AS entry_commit
\gset

\if :entry_mutate
    BEGIN;
\else
    BEGIN READ ONLY;
\endif

SET LOCAL lock_timeout='2s';
SET LOCAL statement_timeout='30s';
SET LOCAL idle_in_transaction_session_timeout='30s';
SET LOCAL search_path=pg_catalog,public;

SELECT
    set_config('obrportal.entry_db', :'entry_db', true) AS db,
    set_config('obrportal.entry_login', :'entry_login', true) AS login,
    set_config('obrportal.entry_role', :'entry_api_role', true) AS role,
    set_config('obrportal.entry_owner', :'entry_owner', true) AS owner,
    set_config('obrportal.entry_mode', :'entry_mode', true) AS mode
\gset

DO $preflight$
DECLARE
    login_role name := current_setting('obrportal.entry_login');
    api_role name := current_setting('obrportal.entry_role');
    owner_role name := current_setting('obrportal.entry_owner');
    mode text := current_setting('obrportal.entry_mode');
BEGIN
    IF mode NOT IN ('verify','rehearse','apply') THEN
        RAISE EXCEPTION 'INVALID_ENTRY_MODE';
    END IF;

    IF current_database() <>
        current_setting('obrportal.entry_db')
        OR inet_server_addr() IS NOT NULL
    THEN
        RAISE EXCEPTION 'WRONG_DATABASE_OR_NONLOCAL_SOCKET';
    END IF;

    IF mode='verify'
       AND current_setting('transaction_read_only') <> 'on'
    THEN
        RAISE EXCEPTION 'VERIFY_MUST_BE_READ_ONLY';
    END IF;

    IF login_role=api_role OR login_role=owner_role
       OR api_role=owner_role
    THEN
        RAISE EXCEPTION 'ROLES_MUST_BE_DISTINCT';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_roles
        WHERE rolname=login_role AND rolcanlogin
    ) OR NOT EXISTS (
        SELECT 1 FROM pg_roles
        WHERE rolname=api_role AND NOT rolcanlogin
    ) OR NOT EXISTS (
        SELECT 1 FROM pg_roles WHERE rolname=owner_role
    ) THEN
        RAISE EXCEPTION 'ROLE_CONTRACT_INVALID';
    END IF;

    IF EXISTS (
        SELECT 1 FROM pg_roles
        WHERE rolname IN (login_role,api_role)
          AND (
            rolsuper OR rolcreatedb OR rolcreaterole
            OR rolreplication OR rolbypassrls
          )
    ) THEN
        RAISE EXCEPTION 'PRIVILEGED_APPLICATION_ROLE';
    END IF;

    IF NOT pg_has_role(login_role,api_role,'USAGE')
       OR pg_has_role(login_role,owner_role,'MEMBER')
       OR pg_has_role(api_role,owner_role,'MEMBER')
    THEN
        RAISE EXCEPTION 'ROLE_INHERITANCE_INVALID';
    END IF;

    IF EXISTS (
        SELECT 1 FROM pg_roles r
        WHERE r.rolcanlogin AND NOT r.rolsuper
          AND r.rolname <> login_role
          AND pg_has_role(r.oid,api_role::regrole,'MEMBER')
    ) THEN
        RAISE EXCEPTION 'UNEXPECTED_API_ROLE_CONSUMER';
    END IF;

    IF NOT has_schema_privilege(login_role,'public','USAGE')
       OR has_schema_privilege(login_role,'public','CREATE')
       OR has_schema_privilege(api_role,'public','CREATE')
    THEN
        RAISE EXCEPTION 'SCHEMA_PRIVILEGES_INVALID';
    END IF;

    IF (
        SELECT count(*)
        FROM pg_class c
        JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='public'
          AND c.relname IN (
            'competitions',
            'competition_memberships',
            'competition_applications'
          )
          AND c.relkind='r'
          AND pg_get_userbyid(c.relowner)=owner_role
          AND NOT c.relrowsecurity
          AND NOT c.relforcerowsecurity
    ) <> 3 THEN
        RAISE EXCEPTION 'TABLE_CONTRACT_CHANGED';
    END IF;

    IF (
        SELECT count(*)
        FROM pg_class c
        JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='public'
          AND c.relname LIKE 'competition%'
          AND c.relkind IN ('r','p')
    ) <> 11 THEN
        RAISE EXCEPTION 'COMPETITION_TABLE_SET_CHANGED';
    END IF;

    IF (
        SELECT count(*)
        FROM pg_attribute a
        JOIN pg_class c ON c.oid=a.attrelid
        JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='public'
          AND a.attnum>0 AND NOT a.attisdropped
          AND ((c.relname::text,a.attname::text) IN (VALUES ('competitions','active_consent_revision_id'),
('competitions','slug'),
('competitions','title'),
('competitions','status'),
('competitions','timezone'),
('competitions','applications_open_at'),
('competitions','applications_close_at'),
('competitions','id'),
('competitions','created_at'),
('competitions','updated_at'),
('competition_memberships','competition_id'),
('competition_memberships','user_id'),
('competition_memberships','role_code'),
('competition_memberships','state'),
('competition_memberships','verified_by_user_id'),
('competition_memberships','verified_at'),
('competition_memberships','revoked_at'),
('competition_applications','status'),
('competition_applications','competition_id'),
('competition_applications','user_id')))
    ) <> 20 THEN
        RAISE EXCEPTION 'REQUIRED_COLUMN_SET_CHANGED';
    END IF;

    IF mode <> 'verify'
       AND current_user <> owner_role
       AND NOT (
          SELECT rolsuper FROM pg_roles
          WHERE rolname=current_user
       )
    THEN
        RAISE EXCEPTION 'UNAUTHORIZED_GRANTOR';
    END IF;
END
$preflight$;

SELECT 'ACL_PREFLIGHT=PASS';

DO $acl_check$
DECLARE
    login_role name := current_setting('obrportal.entry_login');
    api_role name := current_setting('obrportal.entry_role');
    owner_role name := current_setting('obrportal.entry_owner');
    mode text := current_setting('obrportal.entry_mode');
    effective_count integer;
    direct_count integer;
BEGIN
    -- No full-table access on competition tables.
    IF EXISTS (
        SELECT 1
        FROM pg_class c
        JOIN pg_namespace n ON n.oid=c.relnamespace
        CROSS JOIN (
            VALUES (login_role),(api_role)
        ) r(role_name)
        CROSS JOIN unnest(ARRAY[
            'SELECT','INSERT','UPDATE','DELETE',
            'TRUNCATE','REFERENCES','TRIGGER'
        ]) p(privilege)
        WHERE n.nspname='public'
          AND c.relname LIKE 'competition%'
          AND c.relkind IN ('r','p')
          AND has_table_privilege(
              r.role_name,c.oid,p.privilege
          )
    ) THEN
        RAISE EXCEPTION 'EXCESS_TABLE_PRIVILEGE';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM pg_class c
        JOIN pg_namespace n ON n.oid=c.relnamespace
        CROSS JOIN (
            VALUES (login_role),(api_role)
        ) r(role_name)
        CROSS JOIN unnest(ARRAY[
            'INSERT','UPDATE','REFERENCES',
            'SELECT WITH GRANT OPTION'
        ]) p(privilege)
        WHERE n.nspname='public'
          AND c.relname LIKE 'competition%'
          AND c.relkind IN ('r','p')
          AND has_any_column_privilege(
              r.role_name,c.oid,p.privilege
          )
    ) THEN
        RAISE EXCEPTION 'EXCESS_COLUMN_PRIVILEGE';
    END IF;

    -- Reject any SELECT outside the exact allowlist.
    IF EXISTS (
        SELECT 1
        FROM pg_attribute a
        JOIN pg_class c ON c.oid=a.attrelid
        JOIN pg_namespace n ON n.oid=c.relnamespace
        CROSS JOIN (
            VALUES (login_role),(api_role)
        ) r(role_name)
        WHERE n.nspname='public'
          AND c.relname LIKE 'competition%'
          AND c.relkind IN ('r','p')
          AND a.attnum>0 AND NOT a.attisdropped
          AND NOT ((c.relname::text,a.attname::text) IN (VALUES ('competitions','active_consent_revision_id'),
('competitions','slug'),
('competitions','title'),
('competitions','status'),
('competitions','timezone'),
('competitions','applications_open_at'),
('competitions','applications_close_at'),
('competitions','id'),
('competitions','created_at'),
('competitions','updated_at'),
('competition_memberships','competition_id'),
('competition_memberships','user_id'),
('competition_memberships','role_code'),
('competition_memberships','state'),
('competition_memberships','verified_by_user_id'),
('competition_memberships','verified_at'),
('competition_memberships','revoked_at'),
('competition_applications','status'),
('competition_applications','competition_id'),
('competition_applications','user_id')))
          AND has_column_privilege(
              r.role_name,c.oid,a.attnum,'SELECT'
          )
    ) THEN
        RAISE EXCEPTION 'UNAPPROVED_COLUMN_SELECT';
    END IF;

    SELECT count(*) INTO effective_count
    FROM pg_attribute a
    JOIN pg_class c ON c.oid=a.attrelid
    JOIN pg_namespace n ON n.oid=c.relnamespace
    CROSS JOIN (
        VALUES (login_role),(api_role)
    ) r(role_name)
    WHERE n.nspname='public'
      AND a.attnum>0 AND NOT a.attisdropped
      AND ((c.relname::text,a.attname::text) IN (VALUES ('competitions','active_consent_revision_id'),
('competitions','slug'),
('competitions','title'),
('competitions','status'),
('competitions','timezone'),
('competitions','applications_open_at'),
('competitions','applications_close_at'),
('competitions','id'),
('competitions','created_at'),
('competitions','updated_at'),
('competition_memberships','competition_id'),
('competition_memberships','user_id'),
('competition_memberships','role_code'),
('competition_memberships','state'),
('competition_memberships','verified_by_user_id'),
('competition_memberships','verified_at'),
('competition_memberships','revoked_at'),
('competition_applications','status'),
('competition_applications','competition_id'),
('competition_applications','user_id')))
      AND has_column_privilege(
          r.role_name,c.oid,a.attnum,'SELECT'
      );

    SELECT count(*) INTO direct_count
    FROM pg_attribute a
    JOIN pg_class c ON c.oid=a.attrelid
    JOIN pg_namespace n ON n.oid=c.relnamespace
    CROSS JOIN LATERAL aclexplode(a.attacl) x
    WHERE n.nspname='public'
      AND a.attnum>0 AND NOT a.attisdropped
      AND ((c.relname::text,a.attname::text) IN (VALUES ('competitions','active_consent_revision_id'),
('competitions','slug'),
('competitions','title'),
('competitions','status'),
('competitions','timezone'),
('competitions','applications_open_at'),
('competitions','applications_close_at'),
('competitions','id'),
('competitions','created_at'),
('competitions','updated_at'),
('competition_memberships','competition_id'),
('competition_memberships','user_id'),
('competition_memberships','role_code'),
('competition_memberships','state'),
('competition_memberships','verified_by_user_id'),
('competition_memberships','verified_at'),
('competition_memberships','revoked_at'),
('competition_applications','status'),
('competition_applications','competition_id'),
('competition_applications','user_id')))
      AND x.grantee=api_role::regrole
      AND x.grantor=owner_role::regrole
      AND x.privilege_type='SELECT'
      AND NOT x.is_grantable;

    IF effective_count=40 AND direct_count=20 THEN
        PERFORM set_config(
            'obrportal.entry_acl_state','complete',true
        );
    ELSIF effective_count=0 AND direct_count=0
          AND mode <> 'verify'
    THEN
        PERFORM set_config(
            'obrportal.entry_acl_state','absent',true
        );
    ELSE
        RAISE EXCEPTION 'PARTIAL_OR_MISSING_ACL';
    END IF;
END
$acl_check$;

SELECT
    current_setting('obrportal.entry_acl_state')='absent'
    AS entry_missing
\gset

\if :entry_mutate
    \if :entry_missing

        SET LOCAL ROLE :"entry_owner";

        GRANT SELECT (
            active_consent_revision_id,
            slug,title,status,timezone,
            applications_open_at,applications_close_at,
            id,created_at,updated_at
        ) ON TABLE public.competitions
        TO :"entry_api_role";

        GRANT SELECT (
            competition_id,user_id,role_code,state,
            verified_by_user_id,verified_at,revoked_at
        ) ON TABLE public.competition_memberships
        TO :"entry_api_role";

        GRANT SELECT (
            status,competition_id,user_id
        ) ON TABLE public.competition_applications
        TO :"entry_api_role";

        RESET ROLE;

        SELECT 'ACL_GRANTS_EXECUTED=3';
    \else
        SELECT 'ACL_ALREADY_COMPLETE=PASS';
    \endif
\endif

-- All postconditions are required before COMMIT.
SELECT set_config(
    'obrportal.entry_mode','verify',true
) AS mode
\gset

DO $acl_check$
DECLARE
    login_role name := current_setting('obrportal.entry_login');
    api_role name := current_setting('obrportal.entry_role');
    owner_role name := current_setting('obrportal.entry_owner');
    mode text := current_setting('obrportal.entry_mode');
    effective_count integer;
    direct_count integer;
BEGIN
    -- No full-table access on competition tables.
    IF EXISTS (
        SELECT 1
        FROM pg_class c
        JOIN pg_namespace n ON n.oid=c.relnamespace
        CROSS JOIN (
            VALUES (login_role),(api_role)
        ) r(role_name)
        CROSS JOIN unnest(ARRAY[
            'SELECT','INSERT','UPDATE','DELETE',
            'TRUNCATE','REFERENCES','TRIGGER'
        ]) p(privilege)
        WHERE n.nspname='public'
          AND c.relname LIKE 'competition%'
          AND c.relkind IN ('r','p')
          AND has_table_privilege(
              r.role_name,c.oid,p.privilege
          )
    ) THEN
        RAISE EXCEPTION 'EXCESS_TABLE_PRIVILEGE';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM pg_class c
        JOIN pg_namespace n ON n.oid=c.relnamespace
        CROSS JOIN (
            VALUES (login_role),(api_role)
        ) r(role_name)
        CROSS JOIN unnest(ARRAY[
            'INSERT','UPDATE','REFERENCES',
            'SELECT WITH GRANT OPTION'
        ]) p(privilege)
        WHERE n.nspname='public'
          AND c.relname LIKE 'competition%'
          AND c.relkind IN ('r','p')
          AND has_any_column_privilege(
              r.role_name,c.oid,p.privilege
          )
    ) THEN
        RAISE EXCEPTION 'EXCESS_COLUMN_PRIVILEGE';
    END IF;

    -- Reject any SELECT outside the exact allowlist.
    IF EXISTS (
        SELECT 1
        FROM pg_attribute a
        JOIN pg_class c ON c.oid=a.attrelid
        JOIN pg_namespace n ON n.oid=c.relnamespace
        CROSS JOIN (
            VALUES (login_role),(api_role)
        ) r(role_name)
        WHERE n.nspname='public'
          AND c.relname LIKE 'competition%'
          AND c.relkind IN ('r','p')
          AND a.attnum>0 AND NOT a.attisdropped
          AND NOT ((c.relname::text,a.attname::text) IN (VALUES ('competitions','active_consent_revision_id'),
('competitions','slug'),
('competitions','title'),
('competitions','status'),
('competitions','timezone'),
('competitions','applications_open_at'),
('competitions','applications_close_at'),
('competitions','id'),
('competitions','created_at'),
('competitions','updated_at'),
('competition_memberships','competition_id'),
('competition_memberships','user_id'),
('competition_memberships','role_code'),
('competition_memberships','state'),
('competition_memberships','verified_by_user_id'),
('competition_memberships','verified_at'),
('competition_memberships','revoked_at'),
('competition_applications','status'),
('competition_applications','competition_id'),
('competition_applications','user_id')))
          AND has_column_privilege(
              r.role_name,c.oid,a.attnum,'SELECT'
          )
    ) THEN
        RAISE EXCEPTION 'UNAPPROVED_COLUMN_SELECT';
    END IF;

    SELECT count(*) INTO effective_count
    FROM pg_attribute a
    JOIN pg_class c ON c.oid=a.attrelid
    JOIN pg_namespace n ON n.oid=c.relnamespace
    CROSS JOIN (
        VALUES (login_role),(api_role)
    ) r(role_name)
    WHERE n.nspname='public'
      AND a.attnum>0 AND NOT a.attisdropped
      AND ((c.relname::text,a.attname::text) IN (VALUES ('competitions','active_consent_revision_id'),
('competitions','slug'),
('competitions','title'),
('competitions','status'),
('competitions','timezone'),
('competitions','applications_open_at'),
('competitions','applications_close_at'),
('competitions','id'),
('competitions','created_at'),
('competitions','updated_at'),
('competition_memberships','competition_id'),
('competition_memberships','user_id'),
('competition_memberships','role_code'),
('competition_memberships','state'),
('competition_memberships','verified_by_user_id'),
('competition_memberships','verified_at'),
('competition_memberships','revoked_at'),
('competition_applications','status'),
('competition_applications','competition_id'),
('competition_applications','user_id')))
      AND has_column_privilege(
          r.role_name,c.oid,a.attnum,'SELECT'
      );

    SELECT count(*) INTO direct_count
    FROM pg_attribute a
    JOIN pg_class c ON c.oid=a.attrelid
    JOIN pg_namespace n ON n.oid=c.relnamespace
    CROSS JOIN LATERAL aclexplode(a.attacl) x
    WHERE n.nspname='public'
      AND a.attnum>0 AND NOT a.attisdropped
      AND ((c.relname::text,a.attname::text) IN (VALUES ('competitions','active_consent_revision_id'),
('competitions','slug'),
('competitions','title'),
('competitions','status'),
('competitions','timezone'),
('competitions','applications_open_at'),
('competitions','applications_close_at'),
('competitions','id'),
('competitions','created_at'),
('competitions','updated_at'),
('competition_memberships','competition_id'),
('competition_memberships','user_id'),
('competition_memberships','role_code'),
('competition_memberships','state'),
('competition_memberships','verified_by_user_id'),
('competition_memberships','verified_at'),
('competition_memberships','revoked_at'),
('competition_applications','status'),
('competition_applications','competition_id'),
('competition_applications','user_id')))
      AND x.grantee=api_role::regrole
      AND x.grantor=owner_role::regrole
      AND x.privilege_type='SELECT'
      AND NOT x.is_grantable;

    IF effective_count=40 AND direct_count=20 THEN
        PERFORM set_config(
            'obrportal.entry_acl_state','complete',true
        );
    ELSIF effective_count=0 AND direct_count=0
          AND mode <> 'verify'
    THEN
        PERFORM set_config(
            'obrportal.entry_acl_state','absent',true
        );
    ELSE
        RAISE EXCEPTION 'PARTIAL_OR_MISSING_ACL';
    END IF;
END
$acl_check$;

SELECT 'EXACT_COLUMN_ALLOWLIST=PASS';
SELECT 'DIRECT_COLUMN_GRANTS=20';
SELECT 'COMPETITION_WRITE_ACCESS=DENIED';
SELECT 'EXCESS_PRIVILEGES=DENIED';

SET LOCAL ROLE :"entry_login";

SELECT
    active_consent_revision_id,
    slug,title,status,timezone,
    applications_open_at,applications_close_at,
    id,created_at,updated_at
FROM public.competitions
WHERE slug='distant-teacher'
LIMIT 0;

SELECT 'COMPETITIONS_QUERY=PASS';

SELECT competition_id,user_id,role_code,state,
       verified_by_user_id,verified_at,revoked_at
FROM public.competition_memberships
WHERE competition_id IS NOT NULL
  AND user_id IS NOT NULL
ORDER BY role_code
LIMIT 0;

SELECT 'MEMBERSHIP_QUERY=PASS';

SELECT status FROM public.competition_applications
WHERE competition_id IS NOT NULL
  AND user_id IS NOT NULL
LIMIT 0;

SELECT 'APPLICATION_STATUS_QUERY=PASS';

SELECT r.code
FROM public.roles r
JOIN public.user_roles ur ON ur.role_id=r.id
WHERE ur.user_id IS NOT NULL
  AND ur.organization_id IS NULL
  AND r.code IN (
    'competition_participant',
    'competition_expert',
    'competition_committee'
  )
ORDER BY r.code
LIMIT 0;

SELECT 'GLOBAL_ROLE_QUERY=PASS';

RESET ROLE;

\if :entry_commit
    COMMIT;
    SELECT 'ACL_TRANSACTION=COMMITTED';
\else
    ROLLBACK;
    SELECT 'ACL_TRANSACTION=ROLLED_BACK';
\endif

SELECT 'ENTRY_RUNTIME_ACL=PASS';

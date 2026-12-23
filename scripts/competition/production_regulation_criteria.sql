-- Apply against the qualified production revision after reviewing the preflight
-- and the rehearsal. Use psql -X -v ON_ERROR_STOP=1 with UTF-8 input.
-- Use -v restore_legacy=on to roll back while the contest is still empty.
\set ON_ERROR_STOP on
\if :{?restore_legacy}
\else
    \set restore_legacy off
\endif
BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '30s';
SET LOCAL search_path = pg_catalog, public;
SET LOCAL obrportal.restore_legacy = :'restore_legacy';

LOCK TABLE public.alembic_version, public.competition_runtime_contract,
    public.competitions, public.competition_workspace_settings,
    public.competition_applications, public.competition_jury_assignments
    IN SHARE ROW EXCLUSIVE MODE;

DO $migration$
DECLARE
    target_id varchar;
    changed integer;
    legacy constant jsonb :=
        '[{"code":"clarity","label":"Ясность","max":10},
          {"code":"method","label":"Методика","max":10},
          {"code":"presentation","label":"Представление","max":10}]';
    regulation constant jsonb :=
        '[{"code":"regulation_compliance","label":"Соответствует требованиям, представленным в Положении о Конкурсе","max":5},
          {"code":"novelty","label":"Имеет новизну","max":5},
          {"code":"innovation_advantage","label":"Показывает преимущество новации","max":5},
          {"code":"methodological_problem","label":"Решает методические проблемы, над которыми работает педагог","max":5},
          {"code":"curriculum_compliance","label":"Не противоречит учебным программам","max":5}]';
    original_guard text;
    migration_guard text;
    previous_criteria jsonb;
    next_criteria jsonb;
    restore_legacy constant boolean := current_setting('obrportal.restore_legacy')::boolean;
    frozen_check constant text := 'NEW.criteria IS DISTINCT FROM OLD.criteria';
BEGIN
    IF (SELECT array_agg(version_num ORDER BY version_num) FROM public.alembic_version)
            IS DISTINCT FROM ARRAY['20261221_production_merge']::varchar[]
        OR NOT EXISTS (
            SELECT 1 FROM public.competition_runtime_contract
            WHERE id = 1 AND profile = 'full-operational-v1' AND database_name = current_database()
        ) THEN
        RAISE EXCEPTION 'Unexpected production revision or runtime profile';
    END IF;

    previous_criteria := CASE WHEN restore_legacy THEN regulation ELSE legacy END;
    next_criteria := CASE WHEN restore_legacy THEN legacy ELSE regulation END;
    SELECT c.id INTO STRICT target_id
    FROM public.competitions c
    JOIN public.competition_workspace_settings w ON w.competition_id = c.id
    WHERE c.slug = 'distant-teacher' AND c.status = 'draft' AND NOT w.synthetic
      AND NOT w.applications_enabled AND w.published_results IS NULL AND w.criteria = previous_criteria;

    IF EXISTS (SELECT 1 FROM public.competition_applications WHERE competition_id = target_id)
        OR EXISTS (SELECT 1 FROM public.competition_jury_assignments WHERE competition_id = target_id) THEN
        RAISE EXCEPTION 'Criteria migration requires a competition without applications or jury assignments';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_trigger
        WHERE tgrelid = 'public.competition_workspace_settings'::regclass
          AND tgname = 'competition_workspace_boundary' AND tgenabled IN ('O', 'A')
          AND tgfoid = 'public.guard_competition_workspace_boundary()'::regprocedure
    ) THEN
        RAISE EXCEPTION 'The workspace boundary trigger is unavailable';
    END IF;

    original_guard := pg_get_functiondef('public.guard_competition_workspace_boundary()'::regprocedure);
    IF length(original_guard) - length(replace(original_guard, frozen_check, '')) <> length(frozen_check) THEN
        RAISE EXCEPTION 'Unexpected criteria guard definition';
    END IF;

    ALTER TABLE public.competition_workspace_settings
        DROP CONSTRAINT ck_competition_operational_criteria;
    IF NOT restore_legacy THEN
        EXECUTE format(
            'ALTER TABLE public.competition_workspace_settings ADD CONSTRAINT ck_competition_operational_criteria CHECK (synthetic OR criteria IN (%L::jsonb, %L::jsonb))',
            legacy, regulation
        );
    END IF;

    -- Other sessions see the original function until commit. The replacement
    -- permits exactly one rubric transition and keeps the remaining checks.
    migration_guard := replace(original_guard, frozen_check, format(
        '(%s AND NOT (OLD.competition_id = %L AND OLD.criteria = %L::jsonb AND NEW.criteria = %L::jsonb))',
        frozen_check, target_id, previous_criteria, next_criteria
    ));
    EXECUTE migration_guard;
    UPDATE public.competition_workspace_settings
    SET criteria = next_criteria, version = version + 1, updated_at = clock_timestamp()
    WHERE competition_id = target_id AND criteria = previous_criteria;
    GET DIAGNOSTICS changed = ROW_COUNT;
    EXECUTE original_guard;
    IF changed <> 1 THEN
        RAISE EXCEPTION 'Expected one updated workspace, got %', changed;
    END IF;
    IF restore_legacy THEN
        EXECUTE format(
            'ALTER TABLE public.competition_workspace_settings ADD CONSTRAINT ck_competition_operational_criteria CHECK (synthetic OR criteria = %L::jsonb)',
            legacy
        );
    END IF;
END;
$migration$;

SELECT jsonb_array_length(w.criteria) AS criteria,
       (SELECT sum((criterion->>'max')::integer) FROM jsonb_array_elements(w.criteria) AS criterion) AS maximum
FROM public.competition_workspace_settings w
JOIN public.competitions c ON c.id = w.competition_id
WHERE c.slug = 'distant-teacher' AND NOT w.synthetic;
COMMIT;

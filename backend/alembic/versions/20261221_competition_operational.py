"""Profile isolation and operational preparation; no data conversion.

A qualified production material pipeline is a separate release requirement.
"""
from alembic import op

revision = "20261221_competition_operational"
down_revision = "20261216_competition_intake"
branch_labels = None
depends_on = None

CRITERIA = """[{"code":"clarity","label":"Ясность","max":10},{"code":"method","label":"Методика","max":10},{"code":"presentation","label":"Представление","max":10}]"""

UPGRADE_SQL = [
    "ALTER TABLE public.competition_runtime_contract DROP CONSTRAINT competition_runtime_contract_profile_check",
    "ALTER TABLE public.competition_runtime_contract ADD CONSTRAINT ck_competition_runtime_profile CHECK (profile IN ('full-local-v1','full-operational-v1'))",
    "ALTER TABLE public.competition_workspace_settings DROP CONSTRAINT competition_workspace_settings_synthetic_check",
    f"""ALTER TABLE public.competition_workspace_settings ADD CONSTRAINT ck_competition_operational_criteria
        CHECK (synthetic OR criteria = '{CRITERIA}'::jsonb)""",
    # Existing local rows are unaffected. Operational settings cannot open intake yet.
    """ALTER TABLE public.competition_workspace_settings ADD CONSTRAINT ck_competition_operational_intake_closed
        CHECK (synthetic OR NOT applications_enabled)""",
    """CREATE FUNCTION public.guard_competition_runtime_boundary() RETURNS trigger
       LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
       BEGIN
         PERFORM pg_advisory_xact_lock(hashtext('obrportal.competition.profile-boundary-v1'));
         IF TG_OP='DELETE' THEN
           IF EXISTS (SELECT 1 FROM public.competition_workspace_settings) THEN
             RAISE EXCEPTION 'Workspace runtime contract cannot be deleted' USING ERRCODE='23514';
           END IF;
           RETURN OLD;
         END IF;
         IF NEW.database_name<>current_database() OR EXISTS (
             SELECT 1 FROM public.competition_workspace_settings w
             WHERE w.synthetic IS DISTINCT FROM (NEW.profile='full-local-v1')
         ) THEN
           RAISE EXCEPTION 'Workspace profile mismatch' USING ERRCODE='23514';
         END IF;
         IF TG_OP='UPDATE' AND NEW.profile IS DISTINCT FROM OLD.profile AND EXISTS (
             SELECT 1 FROM public.competition_workspace_settings
         ) THEN
           RAISE EXCEPTION 'Workspace profile is frozen' USING ERRCODE='23514';
         END IF;
         RETURN NEW;
       END $$""",
    """CREATE TRIGGER competition_runtime_boundary BEFORE INSERT OR UPDATE OR DELETE
       ON public.competition_runtime_contract FOR EACH ROW EXECUTE FUNCTION public.guard_competition_runtime_boundary()""",
    """CREATE FUNCTION public.guard_competition_workspace_boundary() RETURNS trigger
       LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
       BEGIN
         PERFORM pg_advisory_xact_lock(hashtext('obrportal.competition.profile-boundary-v1'));
         IF TG_OP='UPDATE' THEN
           IF NEW.synthetic IS DISTINCT FROM OLD.synthetic OR NEW.competition_id IS DISTINCT FROM OLD.competition_id THEN
             RAISE EXCEPTION 'Workspace identity and mode are immutable' USING ERRCODE='23514';
           END IF;
           IF NOT OLD.synthetic AND (NEW.criteria IS DISTINCT FROM OLD.criteria
              OR (OLD.published_results IS NOT NULL AND NEW.published_results IS DISTINCT FROM OLD.published_results)) THEN
             RAISE EXCEPTION 'Operational criteria and published results are immutable' USING ERRCODE='23514';
           END IF;
         END IF;
         IF NOT EXISTS (SELECT 1 FROM public.competition_runtime_contract r WHERE r.id=1
           AND r.database_name=current_database() AND NEW.synthetic=(r.profile='full-local-v1')) THEN
           RAISE EXCEPTION 'Workspace runtime profile mismatch' USING ERRCODE='23514';
         END IF;
         IF NOT NEW.synthetic AND NEW.published_results IS NOT NULL AND (
           NEW.published_results->'synthetic' IS DISTINCT FROM 'false'::jsonb
           OR NEW.published_results->>'method' IS DISTINCT FROM 'competition-mean-v1'
           OR jsonb_typeof(NEW.published_results->'rows') IS DISTINCT FROM 'array'
         ) THEN
           RAISE EXCEPTION 'Operational result profile mismatch' USING ERRCODE='23514';
         END IF;
         RETURN NEW;
       END $$""",
    """CREATE TRIGGER competition_workspace_boundary BEFORE INSERT OR UPDATE
       ON public.competition_workspace_settings FOR EACH ROW EXECUTE FUNCTION public.guard_competition_workspace_boundary()""",
]

def upgrade():
    for sql in UPGRADE_SQL:
        op.execute(sql)

def downgrade():
    raise RuntimeError("Preserve competition data; use reviewed forward repair or coordinated restore")

"""Explicit unapproved local-test document editions; preserve immutable evidence."""
from alembic import op
revision = "20261204_reg3c_local"
down_revision = "20261204_registration_consent"
branch_labels = None
depends_on = None

UPGRADE_SQL = []
for table, prefix in [("competition_rules_revisions", "crr"), ("competition_consent_revisions", "ccr")]:
    UPGRADE_SQL += [
        f"ALTER TABLE public.{table} ADD COLUMN publication_mode varchar(32) NOT NULL DEFAULT 'approved'",
        f"ALTER TABLE public.{table} ALTER COLUMN approval_document_id DROP NOT NULL",
        f"ALTER TABLE public.{table} DROP CONSTRAINT ck_{prefix}_required",
        f"ALTER TABLE public.{table} ADD CONSTRAINT ck_{prefix}_publication_mode CHECK (publication_mode IN ('approved','local_test'))",
        f"ALTER TABLE public.{table} ADD CONSTRAINT ck_{prefix}_required CHECK (length(content)>0 AND length(btrim(document_id))>0 AND length(btrim(version))>0 AND length(btrim(approval_details))>0 AND ((publication_mode='approved' AND approval_document_id IS NOT NULL AND length(btrim(approval_document_id))>0) OR (publication_mode='local_test' AND approval_document_id IS NULL AND approval_details LIKE 'LOCAL TEST ONLY:%' AND convert_from(content,'UTF8') LIKE 'РАБОЧАЯ ТЕСТОВАЯ РЕДАКЦИЯ%')))"
    ]
UPGRADE_SQL += ["""CREATE FUNCTION public.guard_local_test_registration_revision() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
IF NEW.publication_mode='local_test' AND NOT EXISTS (
 SELECT 1 FROM public.competitions c JOIN public.competition_workspace_settings w ON w.competition_id=c.id
 CROSS JOIN public.competition_runtime_contract r
 WHERE c.id=NEW.competition_id AND c.slug='distant-teacher' AND w.synthetic IS TRUE
 AND r.id=1 AND r.profile='full-local-v1' AND r.database_name=current_database()
) THEN RAISE EXCEPTION 'Local test document boundary not confirmed'; END IF;
RETURN NEW;
END $$"""]
for table in ("competition_rules_revisions", "competition_consent_revisions"):
    UPGRADE_SQL += [f"CREATE TRIGGER guard_local_test_revision BEFORE INSERT ON public.{table} FOR EACH ROW EXECUTE FUNCTION public.guard_local_test_registration_revision()"]
def upgrade():
    for sql in UPGRADE_SQL:op.execute(sql)
def downgrade():
    raise RuntimeError("Preserve accepted registration evidence; forward migration only")

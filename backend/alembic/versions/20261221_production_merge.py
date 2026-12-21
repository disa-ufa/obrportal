"""Merge the guarded transition and the byte-identical operational migration."""
from alembic import op

revision = '20261221_production_merge'
down_revision = ('20261221_private_bridge', '20261221_competition_operational')
branch_labels = None
depends_on = None


def upgrade():
    ctx = op.get_context()
    if ctx.config.attributes.get('obrportal_private_bridge') != '5B3C2-ATOMIC' or not op.get_bind().in_transaction():
        raise RuntimeError('PRODUCTION_MERGE_REQUIRES_ATOMIC_RUNNER')
    op.execute("""
DO $merge$
BEGIN
 IF current_setting('obrportal.private_bridge',true) IS DISTINCT FROM '5B3C2-ATOMIC' OR
    (SELECT array_agg(version_num ORDER BY version_num) FROM public.alembic_version)
       IS DISTINCT FROM ARRAY['20261221_competition_operational','20261221_private_bridge']::varchar[] THEN
   RAISE EXCEPTION 'PRODUCTION_MERGE_REVISION';
 END IF;
 IF (SELECT count(*) FROM public.competition_runtime_contract)<>1 OR
    NOT EXISTS (SELECT 1 FROM public.competition_runtime_contract WHERE id=1 AND profile='full-operational-v1' AND database_name=current_database()) OR
    (SELECT count(*) FROM public.competition_workspace_settings)<>1 OR
    NOT EXISTS(SELECT 1 FROM public.competitions c JOIN public.competition_workspace_settings w ON w.competition_id=c.id
      WHERE c.slug='distant-teacher' AND c.status='draft' AND c.applications_open_at IS NULL AND c.applications_close_at IS NULL
      AND w.synthetic IS FALSE AND w.applications_enabled IS FALSE AND w.published_results IS NULL) OR
    (SELECT count(*) FROM public.competition_memberships)<>5 OR
    (SELECT count(*) FROM public.competition_membership_events)<>10 THEN
   RAISE EXCEPTION 'PRODUCTION_MERGE_POSTCONDITION';
 END IF;
 IF (SELECT count(*) FROM pg_constraint WHERE convalidated AND
    ((conrelid='public.competition_runtime_contract'::regclass AND conname='ck_competition_runtime_profile') OR
     (conrelid='public.competition_workspace_settings'::regclass AND conname IN ('ck_competition_operational_criteria','ck_competition_operational_intake_closed'))))<>3 OR
    (SELECT count(*) FROM pg_trigger WHERE NOT tgisinternal AND tgenabled IN ('O','A') AND
    ((tgrelid='public.competition_runtime_contract'::regclass AND tgname='competition_runtime_boundary') OR
     (tgrelid='public.competition_workspace_settings'::regclass AND tgname='competition_workspace_boundary')))<>2 THEN
   RAISE EXCEPTION 'PRODUCTION_MERGE_BOUNDARIES';
 END IF;
END;
$merge$;
""")


def downgrade():
    raise RuntimeError('Preserve competition data; use coordinated restore')

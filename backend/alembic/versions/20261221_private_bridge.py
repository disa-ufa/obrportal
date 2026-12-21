"""Guarded private-pilot transition: exact demo labels to canonical operational labels, same codes/max."""
from alembic import op

revision = '20261221_private_bridge'
down_revision = ('20261202_private_pilot', '20261216_competition_intake')
branch_labels = None
depends_on = None

GUARD = """
DO $bridge$
BEGIN
 IF current_setting('obrportal.private_bridge',true) IS DISTINCT FROM '5B3C2-ATOMIC' THEN
   RAISE EXCEPTION 'PRIVATE_BRIDGE_ATOMIC_GATE';
 END IF;
 IF current_database() <> 'obrportal' OR
    (SELECT array_agg(version_num ORDER BY version_num) FROM public.alembic_version)
       IS DISTINCT FROM ARRAY['20261202_private_pilot','20261216_competition_intake']::varchar[] THEN
   RAISE EXCEPTION 'PRIVATE_BRIDGE_REVISION';
 END IF;
 IF (SELECT count(*) FROM public.competitions)<>1 OR
    (SELECT count(*) FROM public.competition_runtime_contract)<>1 OR
    (SELECT count(*) FROM public.competition_workspace_settings)<>1 OR
    NOT EXISTS (SELECT 1 FROM public.competition_runtime_contract WHERE id=1
      AND profile='full-private-v1' AND database_name=current_database()
      AND marker_sha256 ~ '^[0-9a-f]{64}$') OR
    NOT EXISTS (SELECT 1 FROM public.competitions c JOIN public.competition_workspace_settings w
      ON w.competition_id=c.id WHERE c.slug='distant-teacher' AND c.status='draft'
      AND c.timezone='Asia/Yekaterinburg' AND c.applications_open_at IS NULL
      AND c.applications_close_at IS NULL AND c.active_consent_revision_id IS NULL
      AND c.active_rules_revision_id IS NULL AND c.active_registration_consent_revision_id IS NULL
      AND w.synthetic IS TRUE AND w.applications_enabled IS FALSE AND w.published_results IS NULL
      AND w.criteria=jsonb_build_array(jsonb_build_object('code','clarity','label','ТЕСТ: ясность','max',10),jsonb_build_object('code','method','label','ТЕСТ: методика','max',10),jsonb_build_object('code','presentation','label','ТЕСТ: представление','max',10))) THEN
   RAISE EXCEPTION 'PRIVATE_BRIDGE_CLOSED_PILOT';
 END IF;
 IF (SELECT count(*) FROM public.competition_memberships)<>5 OR
    (SELECT count(*) FROM public.competition_membership_events)<>10 OR
    (SELECT count(*) FROM public.competition_memberships WHERE role_code='competition_committee' AND state='approved')<>2 OR
    (SELECT count(*) FROM public.competition_memberships WHERE role_code='competition_expert' AND state='approved')<>2 OR
    (SELECT count(*) FROM public.competition_memberships WHERE role_code='competition_participant' AND state='approved')<>1 OR
    (SELECT count(*) FROM public.competition_membership_events WHERE event_type='approved')<>5 OR
    (SELECT count(*) FROM public.competition_membership_events WHERE event_type='requested')<>5 OR
    EXISTS(SELECT 1 FROM public.competition_memberships m WHERE NOT EXISTS(
      SELECT 1 FROM public.users u JOIN public.user_roles ur ON ur.user_id=u.id AND ur.organization_id IS NULL
      JOIN public.roles r ON r.id=ur.role_id AND r.code=m.role_code
      JOIN public.competitions c ON c.id=m.competition_id AND c.slug='distant-teacher'
      JOIN public.users vu ON vu.id=m.verified_by_user_id
      WHERE u.id=m.user_id AND u.is_active AND u.is_email_verified AND vu.is_active AND vu.is_email_verified
      AND m.state='approved' AND m.verified_by_user_id<>m.user_id
      AND m.verified_at<=statement_timestamp() AND m.revoked_at IS NULL
      AND (SELECT count(*) FROM public.competition_membership_events e WHERE e.membership_id=m.id
        AND e.competition_id=m.competition_id AND e.user_id=m.user_id
        AND e.membership_version BETWEEN 1 AND m.version)=m.version
      AND EXISTS(SELECT 1 FROM public.competition_membership_events e WHERE e.membership_id=m.id
        AND e.competition_id=m.competition_id AND e.user_id=m.user_id AND e.membership_version=m.version
        AND e.actor_user_id=m.verified_by_user_id AND e.new_state='approved' AND e.event_type='approved')
    )) THEN
   RAISE EXCEPTION 'PRIVATE_BRIDGE_ROLE_EVIDENCE';
 END IF;
 IF EXISTS(SELECT 1 FROM public.competition_applications) OR EXISTS(SELECT 1 FROM public.competition_application_events)
    OR EXISTS(SELECT 1 FROM public.competition_application_consents) OR EXISTS(SELECT 1 FROM public.competition_consent_revisions)
    OR EXISTS(SELECT 1 FROM public.competition_materials) OR EXISTS(SELECT 1 FROM public.competition_material_versions)
    OR EXISTS(SELECT 1 FROM public.competition_submission_materials) OR EXISTS(SELECT 1 FROM public.competition_jury_assignments)
    OR EXISTS(SELECT 1 FROM public.competition_workflow_events) OR EXISTS(SELECT 1 FROM public.competition_draft_request_receipts)
    OR EXISTS(SELECT 1 FROM public.competition_registration_intents) OR EXISTS(SELECT 1 FROM public.competition_rules_revisions) THEN
   RAISE EXCEPTION 'PRIVATE_BRIDGE_NONEMPTY_PILOT_DATA';
 END IF;
END;
$bridge$;
"""


def upgrade():
    # The private and local histories are joined without rewriting either.
    # Only the external transaction runner may execute both migration phases.
    ctx = op.get_context()
    if ctx.config.attributes.get('obrportal_private_bridge') != '5B3C2-ATOMIC' or not op.get_bind().in_transaction():
        raise RuntimeError('PRIVATE_BRIDGE_REQUIRES_ATOMIC_RUNNER')
    op.execute(GUARD)
    op.execute('ALTER TABLE public.competition_runtime_contract DROP CONSTRAINT competition_runtime_contract_profile_check')
    op.execute("UPDATE public.competition_runtime_contract SET profile='full-operational-v1' WHERE id=1 AND profile='full-private-v1'")
    # Keep the original constraint names so the unchanged operational revision can consume them.
    op.execute("ALTER TABLE public.competition_runtime_contract ADD CONSTRAINT competition_runtime_contract_profile_check CHECK (profile='full-operational-v1')")
    op.execute('ALTER TABLE public.competition_workspace_settings DROP CONSTRAINT competition_workspace_settings_synthetic_check')
    op.execute("UPDATE public.competition_workspace_settings SET synthetic=false, criteria=jsonb_build_array(jsonb_build_object('code','clarity','label','Ясность','max',10),jsonb_build_object('code','method','label','Методика','max',10),jsonb_build_object('code','presentation','label','Представление','max',10)) WHERE synthetic IS TRUE AND criteria=jsonb_build_array(jsonb_build_object('code','clarity','label','ТЕСТ: ясность','max',10),jsonb_build_object('code','method','label','ТЕСТ: методика','max',10),jsonb_build_object('code','presentation','label','ТЕСТ: представление','max',10))")
    op.execute('ALTER TABLE public.competition_workspace_settings ADD CONSTRAINT competition_workspace_settings_synthetic_check CHECK (NOT synthetic)')


def downgrade():
    raise RuntimeError('Restore the coordinated backup; preserve pilot and membership history')

import io
import runpy
from pathlib import Path
import re
import unittest
from types import SimpleNamespace as NS
from sqlalchemy import ForeignKeyConstraint, UniqueConstraint
from sqlalchemy.orm import configure_mappers
from sqlalchemy.schema import CreateTable, AddConstraint
from sqlalchemy.dialects.postgresql import dialect
from alembic.migration import MigrationContext
from alembic.operations import Operations
from app.models.base import Base
from app.models.competition import CompetitionApplication
from app.models.competition_audit import CompetitionApplicationEvent
from app.models.competition_material import CompetitionMaterial as Material, CompetitionMaterialVersion as Version, CompetitionSubmissionMaterial as Snapshot
from app.services import competition_material_rules as rules
from app.api.v1.competition import _approved_submission_consent, _is_consent_revision_approved


def load_material_migration():
    return NS(**runpy.run_path(str(
        Path(__file__).resolve().parents[2]
        / "alembic/versions/20261122_competition_material_c38b.py"
    )))


def constraint(cls, name):
    return next(c for c in cls.__table__.constraints if c.name == name)


def normalized(sql):
    return re.sub(r'\s+', ' ', str(sql)).strip()


class MaterialMetadataTests(unittest.TestCase):
    def test_mapper_compatibility(self): configure_mappers()

    def test_material_identity(self):
        self.assertTrue(Material.__table__.c.id.primary_key)
        self.assertNotIn('owner_user_id', Material.__table__.c)
        self.assertEqual(list(constraint(Material,'uq_cm_slot').columns.keys()), ['application_id','slot_key'])

    def test_application_competition_fk(self):
        c=constraint(Material,'fk_cm_application')
        self.assertEqual([e.target_fullname for e in c.elements], ['competition_applications.id','competition_applications.competition_id'])
        self.assertEqual(list(constraint(CompetitionApplication,'uq_ca_id_competition').columns.keys()),['id','competition_id'])

    def test_current_ready_same_material(self):
        c=constraint(Material,'fk_cm_current_ready')
        self.assertTrue(c.use_alter)
        self.assertEqual(list(c.columns.keys()),['current_version_id','id','current_version_status'])
        self.assertEqual([e.target_fullname for e in c.elements],['competition_material_versions.id','competition_material_versions.material_id','competition_material_versions.technical_status'])
        self.assertIn("'ready'",str(constraint(Material,'ck_cm_current_ready').sqltext))

    def test_version_unique(self):
        self.assertEqual(list(constraint(Version,'uq_cmv_number').columns.keys()),['material_id','version_number'])

    def test_operation_id_unique(self):
        self.assertEqual(list(constraint(Version,'uq_cmv_operation').columns.keys()),['operation_id'])

    def test_storage_key_unique(self):
        self.assertEqual(list(constraint(Version,'uq_cmv_storage_key').columns.keys()),['storage_key'])

    def test_cross_application_version_fk(self):
        c=constraint(Version,'fk_cmv_material')
        self.assertEqual(list(c.columns.keys()),['material_id','application_id','competition_id'])
        self.assertEqual(len(constraint(Material,'uq_cm_application').columns),3)

    def test_uploader_is_application_owner(self):
        self.assertEqual(list(constraint(Version,'fk_cmv_uploader_owner').columns.keys()),['application_id','uploaded_by_user_id','competition_id'])

    def test_previous_version_same_material_and_number(self):
        self.assertEqual(list(constraint(Version,'fk_cmv_previous').columns.keys()),['previous_version_id','material_id','previous_version_number'])
        self.assertIn('previous_version_number = version_number - 1',str(constraint(Version,'ck_cmv_previous').sqltext))

    def test_positive_numbers_and_sizes(self):
        self.assertIn('version_number >= 1',str(constraint(Version,'ck_cmv_number').sqltext))
        self.assertIn('size_bytes > 0',str(constraint(Version,'ck_cmv_size').sqltext))
        self.assertEqual(str(Version.__table__.c.size_bytes.type),'BIGINT')

    def test_pending_nullable_fields(self):
        for name in ('storage_key','storage_backend','size_bytes','sha256','detected_content_type','ready_at','validation_result'):
            self.assertTrue(Version.__table__.c[name].nullable,name)

    def test_ready_evidence_check(self):
        sql=str(constraint(Version,'ck_cmv_ready_evidence').sqltext)
        for marker in ['storage_key IS NOT NULL','size_bytes IS NOT NULL','sha256 IS NOT NULL',"validation_result->>'decision' = 'passed'",'ready_at >= created_at']:
            self.assertIn(marker,sql)

    def test_storage_key_check_present(self):
        sql=str(constraint(Version,'ck_cmv_storage_identity').sqltext)
        self.assertIn('chr(92)',sql)
        self.assertIn('[[:cntrl:]]',sql)
        self.assertIn("left(storage_key, 1) <> '/'",sql)

    def test_indexes_present(self):
        for cls,name in [(Material,'application_id'),(Material,'competition_id'),(Version,'material_id'),(Version,'application_id'),(Snapshot,'application_id')]:
            self.assertTrue(any(list(i.columns.keys())==[name] for i in cls.__table__.indexes))

    def test_no_history_cascades(self):
        for cls in (Material,Version,Snapshot):
            for c in cls.__table__.constraints:
                if isinstance(c,ForeignKeyConstraint): self.assertEqual(c.ondelete,'RESTRICT')

    def test_snapshot_n_versions_without_duplicate(self):
        self.assertEqual(list(Snapshot.__table__.primary_key.columns.keys()),['submission_event_id','material_version_id'])
        self.assertEqual(list(constraint(Snapshot,'uq_csm_material').columns.keys()),['submission_event_id','material_id'])

    def test_snapshot_submission_event_type(self):
        c=constraint(Snapshot,'fk_csm_submission')
        self.assertEqual(list(c.columns.keys()),['submission_event_id','application_id','submission_event_type'])
        self.assertEqual(len(constraint(CompetitionApplicationEvent,'uq_cae_submission_identity').columns),3)

    def test_snapshot_ready_and_same_application(self):
        self.assertEqual(list(constraint(Snapshot,'fk_csm_ready_version').columns.keys()),['material_version_id','material_id','application_id','version_status'])
        self.assertIn("version_status = 'ready'",str(constraint(Snapshot,'ck_csm_discriminators').sqltext))

    def test_existing_unique_submit_preserved(self):
        index=next(i for i in CompetitionApplicationEvent.__table__.indexes if i.name=='uq_cae_submission')
        self.assertTrue(index.unique)
        self.assertEqual(str(index.dialect_options['postgresql']['where']),"event_type = 'application_submitted'")

    def test_legacy_audit_nullable(self):
        for name in ('material_version_id','material_snapshot_state','material_snapshot_sealed_at'):
            self.assertTrue(CompetitionApplicationEvent.__table__.c[name].nullable)

    def test_audit_version_matches_application(self):
        self.assertEqual(list(constraint(CompetitionApplicationEvent,'fk_cae_material_version').columns.keys()),['material_version_id','application_id'])

    def test_all_model_tables_compile(self):
        for cls in (Material,Version,Snapshot):
            self.assertIn('CREATE TABLE',str(CreateTable(cls.__table__).compile(dialect=dialect())))

    def test_migration_table_parity(self):
        m = load_material_migration()
        for cls in (Material,Version,Snapshot):
            expected=normalized(CreateTable(cls.__table__).compile(dialect=dialect()))
            self.assertIn(expected,{normalized(s) for s in m.UPGRADE_SQL})

    def test_migration_added_constraint_parity(self):
        m = load_material_migration()
        for cls,names in [(CompetitionApplication,['uq_ca_id_competition']),
                          (CompetitionApplicationEvent,['uq_cae_submission_identity','fk_cae_material_version','ck_cae_material_seal','ck_cae_material_subject']),
                          (Material,['fk_cm_current_ready'])]:
            for name in names:
                expected=normalized(AddConstraint(constraint(cls,name)).compile(dialect=dialect()))
                self.assertIn(expected,{normalized(s) for s in m.UPGRADE_SQL})


class MaterialRulesTests(unittest.TestCase):
    def event(self): return NS(event_type='application_submitted',application_id='synthetic-app',material_snapshot_state='building')
    def version(self,id='synthetic-v1',material='synthetic-m1',app='synthetic-app',status='ready'):
        return NS(id=id,material_id=material,application_id=app,technical_status=status)

    def test_policy_unconditionally_denied(self):
        self.assertFalse(rules.MATERIAL_UPLOAD_ENABLED)
        self.assertIsNone(rules.get_approved_material_policy())
        with self.assertRaises(rules.MaterialRulesError):rules.require_material_upload_allowed()

    def test_no_assumed_material_types_or_limits(self):
        self.assertNotIn('APPROVED_MATERIAL_TYPES',vars(rules))
        self.assertNotIn('ALLOWED_MIME_TYPES',vars(rules))
        self.assertNotIn('MAX_FILE_BYTES',vars(rules))

    def test_submit_and_approval_stay_disabled(self):
        self.assertIsNone(_approved_submission_consent())
        self.assertFalse(_is_consent_revision_approved(None))

    def test_technical_states_distinct_from_business(self):
        self.assertEqual(set(rules.TECHNICAL_TRANSITIONS),{'reserved','receiving','quarantined','ready','failed','rejected_security','commit_unknown'})

    def test_valid_technical_transitions(self):
        rules.assert_material_transition('reserved','receiving')
        rules.assert_material_transition('receiving','quarantined')

    def test_ready_requires_policy_and_validation(self):
        for policy,verified in [(False,False),(True,False),(False,True)]:
            with self.assertRaises(rules.MaterialRulesError):rules.assert_material_transition('quarantined','ready',policy_approved=policy,validation_passed=verified)

    def test_synthetic_ready_validation(self):
        rules.assert_material_transition('quarantined','ready',policy_approved=True,validation_passed=True)

    def test_no_ready_rewrite(self):
        with self.assertRaises(rules.MaterialRulesError):rules.assert_material_transition('ready','receiving')
        with self.assertRaises(rules.MaterialRulesError):rules.assert_material_version_mutable('ready')

    def test_unknown_commit_requires_reconciliation(self):
        with self.assertRaises(rules.MaterialRulesError):rules.assert_material_transition('commit_unknown','quarantined')
        rules.assert_material_transition('commit_unknown','quarantined',reconciled=True)

    def test_next_version(self):
        self.assertEqual(rules.next_material_version(1),2)
        for bad in [0,-1,True,'1',None]:
            with self.assertRaises(rules.MaterialRulesError):rules.next_material_version(bad)

    def test_multi_file_snapshot(self):
        values=[self.version(),self.version('synthetic-v2','synthetic-m2')]
        self.assertEqual(rules.validate_snapshot_links(self.event(),values),('synthetic-v1','synthetic-v2'))

    def test_foreign_version_refused(self):
        with self.assertRaises(rules.MaterialRulesError):rules.validate_snapshot_links(self.event(),[self.version(app='foreign')])

    def test_pending_version_refused(self):
        for state in ['reserved','receiving','quarantined','failed','rejected_security','commit_unknown']:
            with self.assertRaises(rules.MaterialRulesError):rules.validate_snapshot_links(self.event(),[self.version(status=state)])

    def test_duplicate_version_refused(self):
        with self.assertRaises(rules.MaterialRulesError):rules.validate_snapshot_links(self.event(),[self.version(),self.version()])

    def test_two_versions_of_same_material_refused(self):
        with self.assertRaises(rules.MaterialRulesError):rules.validate_snapshot_links(self.event(),[self.version(),self.version('synthetic-v2')])

    def test_sealed_snapshot_refused(self):
        event=self.event();event.material_snapshot_state='sealed'
        with self.assertRaises(rules.MaterialRulesError):rules.validate_snapshot_links(event,[self.version()])


class MaterialMigrationTests(unittest.TestCase):
    def test_parent(self):
        m = load_material_migration()
        self.assertEqual(m.revision,'20261122_material_c38b')
        self.assertEqual(m.down_revision,'20261122_consent_c36b')

    def test_offline_upgrade_and_downgrade(self):
        m = load_material_migration()
        for direction in ['upgrade','downgrade']:
            stream=io.StringIO();context=MigrationContext.configure(dialect_name='postgresql',opts={'as_sql':True,'output_buffer':stream})
            with Operations.context(context):getattr(m,direction)()
            sql=stream.getvalue()
            self.assertTrue(sql)
            self.assertNotIn('INSERT INTO',sql)
            if direction=='upgrade':
                self.assertIn('DEFERRABLE INITIALLY DEFERRED',sql)
                self.assertIn('CREATE TABLE competition_submission_materials',sql)
            else:self.assertIn('DROP TABLE competition_material_versions',sql)

    def test_ready_and_history_trigger_contract(self):
        m = load_material_migration()
        sql='\n'.join(m.UPGRADE_SQL)
        for marker in ['Ready version is immutable','Material version history cannot be deleted','Recorded object identity cannot be overwritten','Version must start reserved','Invalid material technical transition']:
            self.assertIn(marker,sql)

    def test_snapshot_seal_trigger_contract(self):
        m = load_material_migration()
        sql='\n'.join(m.UPGRADE_SQL)
        for marker in ['Snapshot insertion requires a building submission event','Submission snapshot is immutable','Submission snapshot must be sealed before commit','Historical submission is immutable','FOR UPDATE','DEFERRABLE INITIALLY DEFERRED']:
            self.assertIn(marker,sql)

    def test_downgrade_dependency_order(self):
        m = load_material_migration()
        sql='\n'.join(m.DOWNGRADE_SQL)
        self.assertLess(sql.index('DROP TRIGGER'),sql.index('DROP TABLE'))
        self.assertLess(sql.index('DROP CONSTRAINT fk_cm_current_ready'),sql.index('DROP TABLE competition_material_versions'))
        self.assertLess(sql.index('DROP TABLE competition_submission_materials'),sql.index('DROP TABLE competition_material_versions'))
        self.assertLess(sql.index('DROP TABLE competition_materials'),sql.index('DROP CONSTRAINT uq_ca_id_competition'))

    def test_no_existing_business_table_changes(self):
        m = load_material_migration()
        sql='\n'.join(m.UPGRADE_SQL)
        for name in ('users','courses','enrollments'):
            self.assertNotIn('ALTER TABLE '+name,sql)
            self.assertNotIn('DROP TABLE '+name,sql)

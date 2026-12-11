import io
import runpy
from pathlib import Path
from types import SimpleNamespace
import unittest
from hashlib import sha256
from sqlalchemy import ForeignKeyConstraint, UniqueConstraint
from sqlalchemy.schema import CreateTable
from sqlalchemy.dialects.postgresql import dialect
from sqlalchemy.orm import configure_mappers
from alembic.migration import MigrationContext
from alembic.operations import Operations
from app.models.competition import Competition, CompetitionApplication
from app.models.competition_audit import CompetitionApplicationConsent as Consent, CompetitionApplicationEvent as Event
from app.models.competition_consent_revision import CompetitionConsentRevision as Revision, compute_revision_hash
from app.api.v1.competition import _approved_submission_consent


class ConsentContractTests(unittest.TestCase):
    def test_mappers(self):
        configure_mappers()

    def test_revision_columns_required(self):
        for name in ('content','version','document_id','content_sha256','publication_mode','registered_by_user_id','registered_at','effective_at'):
            self.assertFalse(Revision.__table__.c[name].nullable)

    def test_approval_is_conditional_on_publication_mode(self):
        self.assertTrue(Revision.__table__.c.approval_document_id.nullable)
        constraints = {c.name: str(c.sqltext) for c in Revision.__table__.constraints if hasattr(c, 'sqltext')}
        self.assertIn("publication_mode = 'approved' AND approval_document_id IS NOT NULL", constraints['ck_ccr_required'])
        self.assertIn("publication_mode = 'local_test' AND approval_document_id IS NULL", constraints['ck_ccr_required'])
        self.assertIn("publication_mode IN ('approved', 'local_test')", constraints['ck_ccr_publication_mode'])

    def test_revision_unique(self):
        self.assertTrue(any(isinstance(c,UniqueConstraint) and list(c.columns.keys())==['document_id','version'] for c in Revision.__table__.constraints))

    def test_active_same_competition(self):
        fk=next(c for c in Competition.__table__.constraints if c.name=='fk_competition_active_consent')
        self.assertEqual(list(fk.columns.keys()),['active_consent_revision_id','id'])
        self.assertTrue(fk.use_alter)
        self.assertEqual([e.target_fullname for e in fk.elements],['competition_consent_revisions.id','competition_consent_revisions.competition_id'])

    def test_legacy_nullable(self):
        for name in ('revision_id','actor_user_id','competition_id','acceptance_method'):
            self.assertTrue(Consent.__table__.c[name].nullable)
        self.assertFalse(Consent.__table__.c.consented_at.nullable)

    def test_owner_fk(self):
        fk=next(c for c in Consent.__table__.constraints if c.name=='fk_cac_owner')
        self.assertEqual(list(fk.columns.keys()),['application_id','actor_user_id','competition_id'])
        self.assertEqual(fk.ondelete,'RESTRICT')

    def test_revision_hash_fk(self):
        fk=next(c for c in Consent.__table__.constraints if c.name=='fk_cac_revision_evidence')
        self.assertEqual(len(fk.elements),4)
        self.assertIn('competition_id',fk.columns)

    def test_acceptance_unique(self):
        c=next(c for c in Consent.__table__.constraints if c.name=='uq_cac_acceptance')
        self.assertEqual(list(c.columns.keys()),['application_id','revision_id'])

    def test_audit_same_application_actor_revision(self):
        c=next(c for c in Event.__table__.constraints if c.name=='fk_cae_consent_evidence')
        self.assertEqual(list(c.columns.keys()),['consent_id','application_id','revision_id','actor_user_id'])
        self.assertEqual(c.ondelete,'RESTRICT')

    def test_indexes(self):
        self.assertIn('ix_cac_revision',{i.name for i in Consent.__table__.indexes})
        ix=next(i for i in Event.__table__.indexes if i.name=='uq_cae_submission')
        self.assertTrue(ix.unique)
        self.assertEqual(str(ix.dialect_options['postgresql']['where']),"event_type = 'application_submitted'")

    def test_server_hash_synthetic_only(self):
        revision=Revision(content=b'SYNTHETIC UNIT TEST ONLY',content_sha256='untrusted')
        compute_revision_hash(None,None,revision)
        self.assertEqual(revision.content_sha256,sha256(revision.content).hexdigest())

    def test_model_ddl(self):
        for cls in (Revision,Competition,CompetitionApplication,Consent,Event):
            self.assertIn('CREATE TABLE',str(CreateTable(cls.__table__).compile(dialect=dialect())))

    def test_default_deny(self):
        self.assertIsNone(_approved_submission_consent())
        self.assertIsNone(Competition().active_consent_revision_id)

    def test_migration_offline_both_directions(self):
        migration = SimpleNamespace(**runpy.run_path(str(
            Path(__file__).resolve().parents[2]
            / "alembic/versions/20261122_competition_consent_c36b.py"
        )))
        self.assertEqual(migration.down_revision,'20261122_distant_teacher_c32b3')
        self.assertEqual(migration.revision,'20261122_consent_c36b')
        for method in ('upgrade','downgrade'):
            output=io.StringIO()
            context=MigrationContext.configure(dialect_name='postgresql',opts={'as_sql':True,'output_buffer':output})
            with Operations.context(context):
                getattr(migration,method)()
            sql=output.getvalue()
            self.assertTrue(sql)
            if method=='upgrade':
                self.assertIn('NOT VALID',sql)
                self.assertIn('CREATE TRIGGER',sql)
                self.assertNotIn('INSERT INTO',sql)
            else:
                self.assertIn('DROP TABLE competition_consent_revisions',sql)

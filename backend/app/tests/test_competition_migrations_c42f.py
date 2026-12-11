"""Offline Alembic graph and frozen DDL emission. No env.py or DB connection."""
import io
from pathlib import Path
import runpy
import unittest
from unittest.mock import patch
from alembic.config import Config
from alembic.script import ScriptDirectory
from alembic.migration import MigrationContext
from alembic.operations import Operations

ROOT=Path(__file__).resolve().parents[2]


class MigrationTests(unittest.TestCase):
    def test_complete_graph(self):
        config=Config()
        config.set_main_option('script_location',str(ROOT/'alembic'))
        scripts=ScriptDirectory.from_config(config)
        self.assertEqual(scripts.get_heads(),['20261204_reg3c_local'])
        self.assertEqual(scripts.get_bases(),['0001_initial_stage6'])
        self.assertEqual(len(list(scripts.walk_revisions())),67)
        previous = '20261126_membership_reopen_guard'
        for revision in (
            '20261201_competition_local_v1',
            '20261202_expert_appointment',
            '20261203_competition_reg_intent',
            '20261203_reg_attempt_history',
            '20261204_competition_rules',
            '20261204_registration_consent',
            '20261204_reg3c_local',
        ):
            self.assertEqual(
                scripts.get_revision(revision).down_revision,
                previous,
            )
            previous = revision
        self.assertEqual(
            scripts.get_revision('20261126_membership_reopen_guard').down_revision,
            '20261125_mintrud_ext_receipt'
        )
        self.assertEqual(
            scripts.get_revision('20261125_mintrud_ext_receipt').down_revision,
            '20261123_receipts_c42f'
        )
        module, sql = self.emit('20261126_membership_reopen_guard.py')
        self.assertIn('DROP CONSTRAINT ck_cme_type', sql)
        self.assertIn('ADD CONSTRAINT ck_cme_type', sql)
        self.assertIn(
            "event_type IN ('requested','approved','rejected','revoked')",
            sql
        )
        self.assertNotIn("'reopened'", sql)
        with self.assertRaises(RuntimeError):
            module['downgrade']()

    def emit(self,name):
        module=runpy.run_path(str(ROOT/'alembic/versions'/name))
        stream=io.StringIO()
        context=MigrationContext.configure(dialect_name='postgresql',opts={'as_sql':True,'output_buffer':stream})
        with patch('alembic.op.execute',Operations(context).execute):
            module['upgrade']()
        return module,stream.getvalue()

    def test_membership_integrity(self):
        module,sql=self.emit('20261123_membership_c42f.py')
        for token in ('CREATE TABLE competition_memberships','CREATE TABLE competition_membership_events',
            'uq_cm_contest_user_role','uq_cm_id_scope','fk_cme_membership_scope','ck_cm_state_evidence',
            'ck_cme_transition','ck_cm_no_self_approval','ON DELETE RESTRICT','DEFERRABLE INITIALLY DEFERRED',
            'membership audit is append-only','membership scope is immutable'):
            self.assertIn(token,sql)
        self.assertIn("previous_state IS NOT DISTINCT FROM 'pending'",sql)
        with self.assertRaises(RuntimeError): module['downgrade']()

    def test_receipt_integrity(self):
        module,sql=self.emit('20261123_draft_receipts_c42f.py')
        for token in ('uq_cdr_contest_user_key','fk_cdr_exact_owner','fk_cdr_audit_event','ck_cdr_evidence',
            'ck_cdr_snapshot','ck_cdr_time','cannot commit reserved draft receipt',
            'completed draft receipt is immutable','REFERENCES competition_application_events',
            'REFERENCES competition_applications','JSONB'):
            self.assertIn(token,sql)
        self.assertNotIn('CREATE TABLE users',sql)
        self.assertNotIn('DROP TABLE',sql)
        self.assertNotIn('ALTER TABLE courses',sql)
        with self.assertRaises(RuntimeError): module['downgrade']()


if __name__=='__main__': unittest.main()

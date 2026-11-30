"""C4.1G proposed DDL tests — compilation and metadata only, no DB used."""
import ast
from pathlib import Path
import unittest

from sqlalchemy import CheckConstraint, ForeignKeyConstraint, UniqueConstraint
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateTable

from app.services.competition_membership_schema_c41g import (
    competition_memberships, competition_membership_events, schema_metadata,
)
from app.services.competition_membership_read_c41f import competition_memberships_query
from app.services.competition_role_scope_c41e import COMPETITION_ROLE_CODES


def constraints(table, kind):
    return {c.name:c for c in table.constraints if isinstance(c,kind)}

class MembershipSchemaTests(unittest.TestCase):
    def test_no_live_orm_registration(self):
        from app.models.base import Base
        self.assertIsNot(schema_metadata, Base.metadata)
        self.assertNotIn('competition_memberships', Base.metadata.tables)

    def test_has_required_table_names(self):
        self.assertEqual(competition_memberships.name,'competition_memberships')
        self.assertEqual(competition_membership_events.name,'competition_membership_events')

    def test_pk_unique_scoped_membership(self):
        u=constraints(competition_memberships,UniqueConstraint)
        self.assertEqual({c.name for c in u['uq_cm_contest_user_role'].columns}, {'competition_id','user_id','role_code'})
        self.assertIn('id',competition_memberships.primary_key.columns)

    def test_proof_reader_columns_match_contract(self):
        required={'competition_id','user_id','role_code','state','verified_by_user_id','verified_at','revoked_at'}
        self.assertTrue(required<=set(competition_memberships.c.keys()))
        sql=str(competition_memberships_query(user_id='u',competition_id='c').compile(dialect=postgresql.dialect(),compile_kwargs={'literal_binds':True}))
        self.assertIn('FROM competition_memberships',sql)

    def test_check_version_and_state(self):
        ch=constraints(competition_memberships,CheckConstraint)
        self.assertIn('ck_cm_version',ch)
        self.assertIn('ck_cm_state',ch)
        self.assertIn('ck_cm_state_evidence',ch)
        self.assertIn('ck_cm_no_self_approval',ch)
        self.assertIn('ck_cm_no_self_rejection',ch)
        self.assertIn('ck_cm_no_self_revocation',ch)

    def test_role_code_only_known_competition_roles(self):
        ch=constraints(competition_memberships,CheckConstraint)
        rule=str(ch['ck_cm_role'].sqltext)
        for role in COMPETITION_ROLE_CODES: self.assertIn("'"+role+"'",rule)
        for role in ('learner_fl','teacher','admin'):
            self.assertNotIn("'"+role+"'",rule)

    def test_approval_evidence_is_required(self):
        rule=str(constraints(competition_memberships,CheckConstraint)['ck_cm_state_evidence'].sqltext)
        self.assertIn("state = 'approved'",rule)
        self.assertIn('verified_by_user_id IS NOT NULL',rule)
        self.assertIn('verified_at IS NOT NULL',rule)
        self.assertIn('revoked_at IS NULL',rule)

    def test_revoked_evidence_required(self):
        rule=str(constraints(competition_memberships,CheckConstraint)['ck_cm_state_evidence'].sqltext)
        self.assertIn("state = 'revoked'",rule)
        self.assertIn('revoked_by_user_id IS NOT NULL',rule)
        self.assertIn('revoked_at >= verified_at',rule)

    def test_foreign_keys_restrict(self):
        fks=[fk for fk in competition_memberships.foreign_keys]
        self.assertEqual(len(fks),6)
        self.assertTrue(all(fk.ondelete=='RESTRICT' for fk in fks))
        self.assertEqual({fk.column.table.name for fk in fks},{'competitions','users'})

    def test_event_scoped_fk(self):
        fk=constraints(competition_membership_events,ForeignKeyConstraint)['fk_cme_membership_scope']
        self.assertEqual({c.name for c in fk.columns},{'membership_id','competition_id','user_id'})
        self.assertEqual(fk.ondelete,'RESTRICT')

    def test_event_unique_version(self):
        u=constraints(competition_membership_events,UniqueConstraint)
        self.assertEqual({c.name for c in u['uq_cme_membership_version'].columns},{'membership_id','membership_version'})

    def test_event_requires_reason(self):
        ck=constraints(competition_membership_events,CheckConstraint)
        self.assertIn('length(trim(reason)) > 0',str(ck['ck_cme_reason'].sqltext))

    def test_event_actor_fk(self):
        self.assertIn('actor_user_id',competition_membership_events.c)
        self.assertEqual(next(iter(competition_membership_events.c.actor_user_id.foreign_keys)).ondelete,'RESTRICT')

    def test_pg_membership_ddl_compiles(self):
        ddl=str(CreateTable(competition_memberships).compile(dialect=postgresql.dialect()))
        self.assertIn('CREATE TABLE competition_memberships',ddl)
        self.assertIn('uq_cm_contest_user_role',ddl)
        self.assertIn('ck_cm_state_evidence',ddl)
        self.assertIn('TIMESTAMP WITH TIME ZONE',ddl)

    def test_pg_event_ddl_compiles(self):
        ddl=str(CreateTable(competition_membership_events).compile(dialect=postgresql.dialect()))
        self.assertIn('CREATE TABLE competition_membership_events',ddl)
        self.assertIn('fk_cme_membership_scope',ddl)
        self.assertIn('uq_cme_membership_version',ddl)

    def test_no_runtime_connect_or_create_all(self):
        p=Path(__file__).parents[1]/'services'/'competition_membership_schema_c41g.py'
        source=p.read_text(encoding='utf-8')
        tree=ast.parse(source)
        calls=[]
        for n in ast.walk(tree):
            if isinstance(n,ast.Call):
                func=n.func
                calls.append(getattr(func,'attr',getattr(func,'id','')))
        for banned in ('create_all','drop_all','create_engine','create_async_engine','execute','commit','flush'):
            self.assertNotIn(banned,calls)

    def test_no_http_or_migration_imports(self):
        p=Path(__file__).parents[1]/'services'/'competition_membership_schema_c41g.py'
        source=p.read_text(encoding='utf-8')
        self.assertNotIn('from fastapi',source)
        self.assertNotIn('from alembic',source)
        self.assertNotIn('op.create_table',source)

if __name__ == '__main__':unittest.main()

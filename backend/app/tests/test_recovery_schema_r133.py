"""Read-only ORM audit against a migrated, signed disposable PostgreSQL stand."""
import pytest
from sqlalchemy import inspect, text
from app.models.base import Base
from app.tests.test_auth_transactions_pg import auth_pg_sessions


@pytest.mark.asyncio
async def test_mapped_competition_and_token_schema_matches_migrations(auth_pg_sessions):
    engine = auth_pg_sessions.auth_pg_engine
    async with engine.connect() as connection:
        def audit(sync):
            db = inspect(sync)
            errors = []
            tables = [t for t in Base.metadata.sorted_tables
                      if t.name.startswith('competition_') or t.name in {'competitions','user_password_tokens'}]
            for table in tables:
                columns = {c['name']: c for c in db.get_columns(table.name, schema='public')}
                for column in table.columns:
                    actual = columns.get(column.name)
                    if actual is None:
                        errors.append((table.name, column.name, 'missing'))
                        continue
                    if actual['nullable'] != column.nullable:
                        errors.append((table.name, column.name, 'nullable',actual['nullable'],column.nullable))
                    if str(actual['type'].compile(dialect=sync.dialect)) != str(column.type.compile(dialect=sync.dialect)):
                        errors.append((table.name, column.name, 'type',str(actual['type']),str(column.type)))
                foreign = {(tuple(f['constrained_columns']),f['referred_table'],tuple(f['referred_columns']),f['options'].get('ondelete'))
                           for f in db.get_foreign_keys(table.name,schema='public')}
                for fk in table.foreign_key_constraints:
                    expected=(tuple(c.name for c in fk.columns),next(iter(fk.elements)).column.table.name,
                              tuple(f.column.name for f in fk.elements),fk.ondelete)
                    if expected not in foreign: errors.append((table.name,'foreign_key',expected))
                indexes={(tuple(i['column_names']),i['unique']) for i in db.get_indexes(table.name,schema='public')}
                for index in table.indexes:
                    if (tuple(c.name for c in index.columns),bool(index.unique)) not in indexes:
                        errors.append((table.name,'index',index.name))
            assert not errors, errors
            assert tables
        await connection.run_sync(audit)
        constraints=(await connection.execute(text("SELECT conname FROM pg_constraint WHERE conrelid='public.competition_registration_intents'::regclass"))).scalars().all()
        assert {'fk_cri_consent_evidence','fk_cri_rules_evidence','fk_cri_membership_scope','ck_cri_pending_token','ck_cri_submission_evidence','ck_cri_document_hashes'} <= set(constraints)
        indexes=(await connection.execute(text("SELECT indexname FROM pg_indexes WHERE schemaname='public' AND tablename='competition_registration_intents'"))).scalars().all()
        assert 'ix_cri_contest_status' in indexes

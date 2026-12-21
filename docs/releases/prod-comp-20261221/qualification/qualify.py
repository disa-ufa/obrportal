"""Qualification only. Use a disposable restored PostgreSQL, never the live DB."""
import asyncio
import importlib.util
import traceback
import hashlib
import os
import re
from pathlib import Path

from alembic import command
from alembic.operations import Operations
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text, event
from sqlalchemy.engine import URL, Engine
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

ROOT = Path(__file__).resolve().parent
PRIVATE = '20261202_private_pilot'
BRIDGE = '20261221_private_bridge'
FINAL = '20261221_production_merge'
GATE = '5B3C2-ATOMIC'
CHANGES = {'competition_runtime_contract': {'profile'}, 'competition_workspace_settings': {'synthetic','criteria'}}
ADDED = {'competition_registration_intents', 'competition_rules_revisions'}


def need(ok, code):
    if not ok:
        raise RuntimeError(code)


def say(k, v='PASS'):
    print(f'{k}={v}', flush=True)


def quote(name):
    return '"' + name.replace('"', '""') + '"'


def scalar(c, q):
    return c.exec_driver_sql(q).scalar_one()


def versions(c):
    return tuple(c.exec_driver_sql('SELECT version_num FROM public.alembic_version ORDER BY version_num').scalars())


def table_columns(c):
    rows = c.execute(text('''SELECT c.table_name,c.column_name FROM information_schema.columns c
        JOIN information_schema.tables t ON t.table_schema=c.table_schema AND t.table_name=c.table_name
        WHERE c.table_schema='public' AND t.table_type='BASE TABLE'
        ORDER BY c.table_name,c.ordinal_position'''))
    res = {}
    for t, col in rows:
        res.setdefault(t, []).append(col)
    return res


def snapshot(c,original):
    """Same projection, canonical ordering, row count and length-prefixed digest; no server-side cursor."""
    result={};now=table_columns(c)
    for name,columns in sorted(original.items()):
        if name=='alembic_version':continue
        need(name in now and set(columns)<=set(now[name]),'ORIGINAL_TABLE_OR_COLUMN_MISSING')
        names=[col for col in columns if col not in CHANGES.get(name,set())]
        need(bool(names),'NO_ORIGINAL_COLUMNS')
        sql=('SELECT to_jsonb(q)::text FROM (SELECT '+','.join(map(quote,names))+
             ' FROM public.'+quote(name)+') q ORDER BY to_jsonb(q)::text COLLATE "C" LIMIT :lim OFFSET :off')
        h=hashlib.sha256();count=0
        while True:
            with c.execute(text(sql),{'lim':512,'off':count}) as r:
                rows=r.fetchall()
            for row in rows:
                b=row[0].encode('utf-8');h.update(len(b).to_bytes(8,'big'));h.update(b);count+=1
            if len(rows)<512:break
        result[name]=(count,h.hexdigest())
    need(scalar(c,"SELECT count(*) FROM pg_cursors WHERE statement LIKE 'SELECT to_jsonb(q)%'")==0,'BUFFERED_SNAPSHOT_ACTIVE_PORTALS')
    return result

def final_check(c, original, baseline):
    need(versions(c) == (FINAL,), 'FINAL_REVISION')
    cols = table_columns(c)
    need(set(cols) == set(original) | ADDED, 'FINAL_TABLE_SET')
    for t in ADDED:
        need(scalar(c, 'SELECT count(*) FROM public.' + quote(t)) == 0, 'NEW_TABLE_NOT_EMPTY')
    need(scalar(c, "SELECT count(*) FROM public.competition_runtime_contract WHERE id=1 AND profile='full-operational-v1' AND database_name=current_database()") == 1, 'FINAL_PROFILE')
    need(scalar(c, """SELECT count(*) FROM public.competitions c JOIN public.competition_workspace_settings w ON w.competition_id=c.id
      WHERE c.slug='distant-teacher' AND c.status='draft' AND c.applications_open_at IS NULL AND c.applications_close_at IS NULL
      AND c.active_rules_revision_id IS NULL AND c.active_registration_consent_revision_id IS NULL
      AND w.synthetic IS FALSE AND w.applications_enabled IS FALSE AND w.published_results IS NULL
      AND w.criteria=jsonb_build_array(jsonb_build_object('code','clarity','label','Ясность','max',10),jsonb_build_object('code','method','label','Методика','max',10),jsonb_build_object('code','presentation','label','Представление','max',10))""") == 1, 'FINAL_CLOSED_INTAKE_AND_CANONICAL_CRITERIA')
    actual = snapshot(c, original)
    mismatches = sorted(t for t in baseline if baseline[t] != actual.get(t))
    if mismatches:
        say('UNEXPECTED_TABLE_DELTAS', ','.join(mismatches))
        raise RuntimeError('ORIGINAL_DATA_CHANGED')
    say('ORIGINAL_TABLE_PROJECTIONS', f'{len(baseline)}/{len(baseline)} PASS')
    say('NEW_EMPTY_TABLES', ','.join(sorted(ADDED)))


def expect_rejected(c, sql, code):
    try:
        with c.begin_nested():
            c.exec_driver_sql(sql)
            raise RuntimeError(code + '_UNEXPECTEDLY_ALLOWED')
    except DBAPIError as e:
        # Fail for unrelated database errors; the contract raises check violations.
        need(getattr(e.orig, 'sqlstate', None) == '23514', code + '_WRONG_SQLSTATE')
        say(code)


def install_literal_adapter(c):
    p=ROOT/'alembic'/'versions'/'20261221_competition_operational.py'
    spec=importlib.util.spec_from_file_location('verified_operational_literal',p)
    m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
    sql=m.UPGRADE_SQL[3]
    digest=hashlib.sha256(sql.encode()).hexdigest()
    need(digest=='74d0ee1773e3a175969df1ef972bbf6178475cced1766c43932ee81ce33f19f2','OPERATIONAL_LITERAL_IDENTITY')
    params=set(text(sql).compile(dialect=c.dialect).params)
    need(params<= {'10'},'UNEXPECTED_STATIC_SQL_BINDS')
    original=Operations.execute
    if params:
        def execute(self,sqltext,*args,**kwargs):
            if isinstance(sqltext,str) and hashlib.sha256(sqltext.encode()).hexdigest()==digest:
                need(not args and set(kwargs)<={'execution_options'} and not kwargs.get('execution_options'),'STATIC_LITERAL_ADAPTER_OPTIONS')
                self.get_bind().exec_driver_sql(sqltext)
                say('EXACT_OPERATIONAL_LITERAL_EXECUTED')
                return None
            return original(self,sqltext,*args,**kwargs)
        Operations.execute=execute
        say('STATIC_LITERAL_ADAPTER_COUNT',1)
    else:
        say('STATIC_LITERAL_ADAPTER_COUNT',0)
    return original


def apply(c):
    with c.begin():
        c.exec_driver_sql("SET LOCAL lock_timeout='3s'")
        c.exec_driver_sql("SET LOCAL statement_timeout='120s'")
        need(scalar(c, 'SELECT current_database()') == 'obrportal', 'DATABASE_NAME')
        need(scalar(c, "SELECT inet_server_addr()::text LIKE '127.0.0.1%'"), 'LOOPBACK_DATABASE')
        need(versions(c) == (PRIVATE,), 'START_REVISION')
        original = table_columns(c)
        need(len(original) == 61, 'START_TABLE_COUNT')
        need(scalar(c, "SELECT count(*) FROM public.competition_workspace_settings WHERE synthetic IS TRUE AND criteria=jsonb_build_array(jsonb_build_object('code','clarity','label','ТЕСТ: ясность','max',10),jsonb_build_object('code','method','label','ТЕСТ: методика','max',10),jsonb_build_object('code','presentation','label','ТЕСТ: представление','max',10))") == 1, 'BASELINE_EXACT_DEMO_CRITERIA')
        say('BASELINE_DEMO_CRITERIA')
        baseline = snapshot(c, original)
        say('BASELINE_TABLE_PROJECTIONS', len(baseline))
        cfg = Config()
        # Escape percent signs because Alembic uses ConfigParser.
        cfg.set_main_option('script_location', str(ROOT / 'alembic').replace('%', '%%'))
        cfg.attributes['connection'] = c
        cfg.attributes['obrportal_private_bridge'] = GATE
        graph = ScriptDirectory.from_config(cfg)
        need(graph.get_heads() == [FINAL], 'ALEMBIC_HEAD')
        need(len(list(graph.walk_revisions())) == 73, 'ALEMBIC_REVISION_COUNT')
        say('NATIVE_ALEMBIC_GRAPH', '73 REVISIONS / ONE HEAD')
        xid = scalar(c, 'SELECT txid_current()')
        c.execute(text("SELECT set_config('obrportal.private_bridge',:v,true)"), {'v': GATE})
        original_execute=install_literal_adapter(c)
        try:
            command.upgrade(cfg, BRIDGE)
            need(c.in_transaction() and scalar(c, 'SELECT txid_current()') == xid and versions(c) == (BRIDGE,), 'BRIDGE_TRANSACTION_OR_REVISION')
            say('PRIVATE_BRIDGE_ATOMIC')
            command.upgrade(cfg, FINAL)
            need(c.in_transaction() and scalar(c, 'SELECT txid_current()') == xid, 'MERGE_TRANSACTION_CHANGED')
            say('OPERATIONAL_AND_MERGE_ATOMIC')
        finally:
            Operations.execute=original_execute
        final_check(c, original, baseline)
        expect_rejected(c, 'UPDATE public.competition_workspace_settings SET applications_enabled=true', 'INTAKE_OPEN_REJECTED')
        expect_rejected(c, 'UPDATE public.competition_workspace_settings SET synthetic=true', 'SYNTHETIC_MODE_CHANGE_REJECTED')
        expect_rejected(c, "UPDATE public.competition_runtime_contract SET profile='full-local-v1'", 'PROFILE_CHANGE_REJECTED')
        final_check(c, original, baseline)
    say('ISOLATED_COMMIT')
    return original, baseline


async def main():
    need(os.environ.get('OBRPORTAL_ISOLATED_QUALIFICATION') == '5B3C2-DISPOSABLE-RESTORE', 'ISOLATED_QUALIFICATION_GATE')
    user = os.environ.get('OBR_QUAL_PG_USER')
    password = os.environ.get('OBR_QUAL_PG_PASSWORD')
    need(bool(user and password), 'DISPOSABLE_CREDENTIALS_REQUIRED')
    url = URL.create('postgresql+asyncpg', username=user, password=password, host='127.0.0.1', port=5432, database='obrportal')
    engine = create_async_engine(url, poolclass=NullPool, echo=False, hide_parameters=True, connect_args={'timeout': 10})
    try:
        async with engine.connect() as conn:
            original, baseline = await conn.run_sync(apply)
        async with engine.connect() as conn:
            async with conn.begin():
                await conn.exec_driver_sql('SET TRANSACTION READ ONLY')
                await conn.run_sync(lambda c: final_check(c, original, baseline))
        say('INDEPENDENT_COMMIT_READBACK')
        say('FINAL_PROFILE', 'full-operational-v1')
        say('CANONICAL_CRITERIA_LABELS')
        say('INTAKE', 'CLOSED')
        say('ROLE_MEMBERSHIPS_AND_HISTORY', 'PRESERVED')
        say('QUALIFICATION', 'PASS')
    finally:
        await engine.dispose()


if __name__ == '__main__':
    try:
        asyncio.run(main())
    except Exception as e:
        # Never disclose SQL parameter values, row contents or credentials.
        msg = str(e)
        if isinstance(e,DBAPIError):
            orig=e.orig;actual=getattr(orig,'__cause__',None) or orig
            state=getattr(orig,'sqlstate',None) or getattr(actual,'sqlstate',None)
            if isinstance(state,str) and re.fullmatch(r'[A-Z0-9]{5}',state):say('SQLSTATE',state)
            say('PG_ERROR_CLASS',type(actual).__name__)
            if e.statement:say('FAILED_SQL_HASH',hashlib.sha256(e.statement.encode()).hexdigest())
        for frame in reversed(traceback.extract_tb(e.__traceback__)):
            p=Path(frame.filename)
            if str(p).startswith('/qualification/') and p.suffix=='.py':
                say('FAILED_SOURCE_FRAME',f'{p.name}:{frame.lineno}');break
        marker = re.search(r'\b(?:PRIVATE_BRIDGE|PRODUCTION_MERGE|ORIGINAL_DATA_CHANGED|FINAL_|START_|BRIDGE_|MERGE_|ISOLATED_|DATABASE_|LOOPBACK_|DISPOSABLE_|ALEMBIC_|INTAKE_|SYNTHETIC_|PROFILE_)[A-Z0-9_]*\b', msg)
        say('QUALIFICATION', 'STOP')
        say('ERROR_CLASS', type(e).__name__)
        if marker:
            say('SAFE_ERROR_CODE', marker.group(0))
        raise SystemExit(1)

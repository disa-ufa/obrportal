"""Factory coverage and fail-closed batch entry contracts; PG covered separately."""
import asyncio
from types import SimpleNamespace
from uuid import uuid4
import pytest
from app.services.registry_session_coordination import coordinate_transaction,MODE_KEY

class Connection:
 def __init__(self,level='read committed',dialect='postgresql'):
  self.dialect=SimpleNamespace(name=dialect);self.level=level;self.calls=[]
 def execute(self,sql,params=None):
  query = str(sql)
  self.calls.append((query, params))
  if query == 'SHOW transaction_isolation':
   return SimpleNamespace(scalar_one=lambda:self.level)
  if query == "SELECT setting::bigint FROM pg_settings WHERE name = 'lock_timeout'":
   value = getattr(self, 'timeout_ms', 0)
   return SimpleNamespace(scalar_one=lambda:value)
  if query == "SELECT set_config('lock_timeout', :value, true)":
   self.timeout_ms = int(params['value'][:-2])
   return SimpleNamespace(scalar_one=lambda:params['value'])
  if query in {
   'SELECT pg_advisory_xact_lock(:namespace, :resource)',
   'SELECT pg_advisory_xact_lock_shared(:namespace, :resource)'
  }:
   assert params == {'namespace':0x4F425250,'resource':0x504F4C31}
   assert self.timeout_ms == 5000
   return SimpleNamespace(scalar_one=lambda:None)
  raise AssertionError("Unexpected SQL: " + query)

@pytest.mark.parametrize('mode',['shared','exclusive'])
def test_first_sql_and_next_autobegin(mode):
 s=SimpleNamespace(info={MODE_KEY:mode});t=SimpleNamespace(nested=False);c=Connection()
 coordinate_transaction(s,t,c)
 assert c.calls[0][0]=='SHOW transaction_isolation'
 assert c.calls[1][0] == "SELECT setting::bigint FROM pg_settings WHERE name = 'lock_timeout'"
 assert c.calls[2] == ("SELECT set_config('lock_timeout', :value, true)", {'value':'5000ms'})
 expected = 'pg_advisory_xact_lock_shared' if mode == 'shared' else 'pg_advisory_xact_lock'
 assert c.calls[3][0] == f'SELECT {expected}(:namespace, :resource)'
 assert c.calls[4] == ("SELECT set_config('lock_timeout', :value, true)", {'value':'0ms'})
 assert len(c.calls) == 5
 assert c.timeout_ms == 0
 assert MODE_KEY not in s.info
 c.calls=[];coordinate_transaction(s,t,c)
 assert c.calls[3][0] == 'SELECT pg_advisory_xact_lock_shared(:namespace, :resource)'
 assert c.calls[4][1] == {'value':'0ms'}
 assert len(c.calls) == 5
 assert c.timeout_ms == 0

def test_nested_savepoint_keeps_outer_fence():
 c=Connection();coordinate_transaction(SimpleNamespace(info={}),SimpleNamespace(nested=True),c);assert not c.calls

@pytest.mark.parametrize('level',['repeatable read','serializable'])
def test_reject_unsafe_isolation_before_fence(level):
 c=Connection(level)
 with pytest.raises(RuntimeError,match='read_committed'):
  coordinate_transaction(SimpleNamespace(info={}),SimpleNamespace(nested=False),c)
 assert len(c.calls)==1

def test_reject_non_postgres():
 with pytest.raises(RuntimeError,match='postgresql_required'):
  coordinate_transaction(SimpleNamespace(info={}),SimpleNamespace(nested=False),Connection(dialect='sqlite'))

@pytest.mark.parametrize('registry',['frdo','mintrud'])
def test_real_batch_service_rejects_missing_boundary_before_source_read(registry):
 from app.services.compliance_registry_batches import create_mintrud_registry_submission_batch,RegistrySubmissionBatchError
 from app.services.frdo_po_batches import create_frdo_registry_submission_batch
 fn=create_frdo_registry_submission_batch if registry=='frdo' else create_mintrud_registry_submission_batch
 with pytest.raises(RegistrySubmissionBatchError,match='batch_transaction_required'):
  asyncio.run(fn(SimpleNamespace(info={}),obligation_ids=[str(uuid4())],generated_by_user_id=str(uuid4())))

@pytest.mark.parametrize('registry',['mintrud','frdo'])
def test_api_auth_and_endpoint_share_fresh_owner(registry):
    from app.main import app
    from app.api.v1 import admin
    from app.services.registry_batch_transaction import get_registry_batch_db

    route = next(
        r for r in app.routes
        if getattr(r, 'path', '') == f'/api/v1/admin/{registry}/batches'
        and 'POST' in r.methods
    )
    deps = route.dependant.dependencies
    session_dependency = next(d for d in deps if d.name == 'session')
    auth = next(d for d in deps if d.name == 'current_user')
    auth_session = next(d for d in auth.dependencies if d.name == 'session')

    expected = (
        admin.get_mintrud_batch_db
        if registry == 'mintrud'
        else get_registry_batch_db
    )

    # Endpoint and authentication must use one cached FastAPI owner.
    assert session_dependency.call is expected
    assert auth_session.call is expected


def test_mintrud_wrapper_reuses_canonical_session(monkeypatch):
    from app.api.v1 import admin

    sentinel = object()
    events = []

    async def synthetic_db():
        events.append('open')
        try:
            yield sentinel
        finally:
            events.append('close')

    monkeypatch.setattr(admin, 'get_registry_batch_db', synthetic_db)

    async def verify():
        sessions = []
        async for session in admin.get_mintrud_batch_db():
            sessions.append(session)
        assert sessions == [sentinel]

    asyncio.run(verify())
    assert events == ['open', 'close']


def test_local_workflow_raw_session_is_explicitly_read_only():
    from pathlib import Path

    path = (
        Path(__file__).parents[1]
        / 'api/v1/mintrud_local_workflow.py'
    )
    source = path.read_text(encoding='utf-8')
    assert 'SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY' in source
    assert 'await session.rollback()' in source


def test_all_application_session_construction_is_accounted_for():
    import ast
    from pathlib import Path
    from app.db.session import AsyncSessionLocal
    from app.services.registry_session_coordination import RegistryCoordinatedSession
    assert AsyncSessionLocal.kw['sync_session_class'] is RegistryCoordinatedSession
    root=Path(__file__).parents[1]
    allowed={
        'create_async_engine': {'db/session.py','db/mintrud_reader.py','mintrud_catalog_cli.py',
            'registry_applicability_inventory_cli.py','registry_applicability_reconciliation_cli.py',
            'services/competition_package_database_observer.py'},
        'async_sessionmaker': {'db/session.py'},
        'AsyncSession': {'mintrud_catalog_cli.py', 'api/v1/mintrud_local_workflow.py', 'db/mintrud_reader.py',
            'services/competition_package_database_observer.py'},
        'create_engine': set(), 'sessionmaker': set(), 'Session': set(),
    }
    for path in root.rglob('*.py'):
        relative=path.relative_to(root)
        if relative.parts[0]=='tests':continue
        tree=ast.parse(path.read_text(encoding='utf-8-sig'))
        for node in ast.walk(tree):
            if not isinstance(node,ast.Call):continue
            name=ast.unparse(node.func).split('.')[-1]
            if name in allowed:
                assert relative.as_posix() in allowed[name], (relative,name)


@pytest.mark.asyncio
@pytest.mark.parametrize("workspace_valid", [True, False])
async def test_dedicated_mintrud_reader_is_fail_closed(
    monkeypatch, workspace_valid
):
    from app.db import mintrud_reader as reader
    from fastapi import HTTPException

    events = []
    bind = object()

    class ReadOnlySession:
        async def __aenter__(self):
            events.append("enter")
            return self

        async def __aexit__(self, *args):
            events.append("exit")

        async def execute(self, statement):
            assert str(statement) == (
                "SET TRANSACTION ISOLATION LEVEL "
                "REPEATABLE READ READ ONLY"
            )
            events.append("read_only")

        async def rollback(self):
            events.append("rollback")

    def session_factory(actual_bind, **kwargs):
        assert actual_bind is bind
        assert kwargs == {
            "autoflush": False, "expire_on_commit": False
        }
        return ReadOnlySession()

    async def verify_workspace(session):
        assert isinstance(session, ReadOnlySession)
        events.append("verify_workspace")
        if not workspace_valid:
            raise reader.unavailable()

    monkeypatch.setattr(reader.settings, "environment", "production")
    monkeypatch.setattr(reader, "reader_engine", lambda: bind)
    monkeypatch.setattr(reader, "AsyncSession", session_factory)
    monkeypatch.setattr(
        reader, "require_mintrud_read_workspace", verify_workspace
    )

    stream = reader.mintrud_readonly_session()

    try:
        if workspace_valid:
            session = await anext(stream)
            assert isinstance(session, ReadOnlySession)
            assert events == ["enter", "read_only", "verify_workspace"]
        else:
            with pytest.raises(HTTPException) as exc:
                await anext(stream)
            assert exc.value.status_code == 409
            assert exc.value.detail["code"] == (
                "mintrud.reader_connection_unverified"
            )
    finally:
        await stream.aclose()

    assert events == [
        "enter", "read_only", "verify_workspace", "rollback", "exit"
    ]

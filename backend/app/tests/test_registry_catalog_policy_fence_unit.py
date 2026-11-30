import asyncio
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlalchemy.exc import DBAPIError
from app.services.registry_session_coordination import RegistryCatalogLockTimeout
from app.services.registry_action_lockset import RegistrySourceFence, RegistryObligationTarget
from app.services.registry_catalog_policy_fence import (
    begin_registry_catalog_policy_fence as begin,
    RegistryCatalogFenceError,
)

E = '00000000-0000-0000-0000-000000000001'
O = '00000000-0000-0000-0000-000000000002'
SOURCES = (RegistrySourceFence('enrollment', E), RegistrySourceFence('course', O))
TARGETS = (RegistryObligationTarget(O, E, 'frdo'),)


class FakeSession:
    def __init__(self):
        self.bind = Mock(spec=AsyncEngine)
        self.bind.dialect = SimpleNamespace(name='postgresql')
        self.new, self.dirty, self.deleted = set(), set(), set()
        self.tx = None
        self.nested = False
        self.sql = []
        self.no_flush = 0
        self.rollbacks = 0
        self.level = 'read committed'
        self.fail_lock = None
        self.lock_timeout_ms = 0
        self._initial_lock_timeout_ms = None
        self.failed_transaction = False

    def in_transaction(self): return self.tx is not None
    def in_nested_transaction(self): return self.nested
    def get_transaction(self): return self.tx

    @property
    @contextmanager
    def no_autoflush(self):
        self.no_flush += 1
        try: yield
        finally: self.no_flush -= 1

    async def begin(self):
        self.tx = SimpleNamespace(is_active=True)
        self._initial_lock_timeout_ms = self.lock_timeout_ms
        self.failed_transaction = False
        return self.tx

    async def rollback(self):
        self.rollbacks += 1
        self.tx.is_active = False
        self.tx = None
        self.lock_timeout_ms = self._initial_lock_timeout_ms
        self._initial_lock_timeout_ms = None
        self.failed_transaction = False

    async def execute(self, statement, params=None):
        assert self.no_flush, 'SQL without no_autoflush'
        sql = str(statement)
        self.sql.append((sql, params))
        assert not self.failed_transaction, 'SQL after transaction failure'
        if sql == 'SHOW transaction_isolation':
            return SimpleNamespace(scalar_one=lambda: self.level)
        if sql == "SELECT setting::bigint FROM pg_settings WHERE name = 'lock_timeout'":
            value = self.lock_timeout_ms
            return SimpleNamespace(scalar_one=lambda: value)
        if sql == "SELECT set_config('lock_timeout', :value, true)":
            assert params is not None
            assert params['value'].endswith('ms')
            self.lock_timeout_ms = int(params['value'][:-2])
            return SimpleNamespace(scalar_one=lambda: params['value'])
        if self.fail_lock and 'pg_advisory' in sql:
            self.failed_transaction = True
            raise self.fail_lock
        return SimpleNamespace(scalar_one=lambda: self.level)

    async def scalar(self, statement):
        assert self.no_flush
        self.sql.append((str(statement), None))
        return SimpleNamespace(id=O, enrollment_id=E, registry='frdo')


@pytest.mark.asyncio
@pytest.mark.parametrize('mode', ['shared', 'exclusive'])
async def test_fresh_rc_no_autoflush_no_commit(mode):
    s = FakeSession()
    lease = await begin(session=s, mode=mode)
    assert s.tx.is_active and s.rollbacks == 0
    assert s.sql[0][0] == 'SHOW transaction_isolation'
    assert s.sql[1][0] == "SELECT setting::bigint FROM pg_settings WHERE name = 'lock_timeout'"
    assert s.sql[2] == (
        "SELECT set_config('lock_timeout', :value, true)",
        {'value': '5000ms'},
    )
    expected_function = 'pg_advisory_xact_lock_shared' if mode == 'shared' else 'pg_advisory_xact_lock'
    assert s.sql[3][0] == f'SELECT {expected_function}(:namespace, :resource)'
    assert 'hashtextextended' not in s.sql[3][0]
    assert s.sql[3][1] == {
        'namespace': 0x4F425250,
        'resource': 0x504F4C31,
    }
    assert len(s.sql[3][1]) == 2
    assert s.sql[4] == (
        "SELECT set_config('lock_timeout', :value, true)",
        {'value': '0ms'},
    )
    assert len(s.sql) == 5
    assert s.lock_timeout_ms == 0
    lease.require_mode(mode)


@pytest.mark.asyncio
@pytest.mark.parametrize('state', ['active', 'nested', 'new', 'dirty', 'deleted', 'connection', 'sqlite'])
async def test_reject_unsafe_before_sql(state):
    s = FakeSession()
    if state == 'active': await s.begin()
    elif state == 'nested': s.nested = True
    elif state == 'connection': s.bind = object()
    elif state == 'sqlite': s.bind.dialect.name = 'sqlite'
    else: getattr(s, state).add(object())
    with pytest.raises(RegistryCatalogFenceError): await begin(session=s, mode='shared')
    assert s.sql == [] and s.rollbacks == 0


@pytest.mark.asyncio
@pytest.mark.parametrize('level', ['repeatable read', 'serializable', 'read uncommitted'])
async def test_non_rc_rolls_back_own_transaction(level):
    s = FakeSession(); s.level = level
    with pytest.raises(ValueError, match='requires_read_committed'):
        await begin(session=s, mode='shared')
    assert len(s.sql) == 1 and s.rollbacks == 1 and s.tx is None


@pytest.mark.asyncio
@pytest.mark.parametrize('failure', [RuntimeError('lock failed'), asyncio.CancelledError()])
async def test_failed_or_cancelled_acquisition_rolls_back(failure):
    s = FakeSession(); s.fail_lock = failure
    with pytest.raises(type(failure)): await begin(session=s, mode='exclusive')
    assert s.tx is None and s.rollbacks == 1
    assert s.lock_timeout_ms == 0
    assert len(s.sql) == 4
    assert 'pg_advisory_xact_lock' in s.sql[-1][0]


@pytest.mark.asyncio
async def test_no_upgrade_or_late_catalog_reacquisition():
    s = FakeSession(); lease = await begin(session=s, mode='shared')
    await lease.source_fences(source_fences=SOURCES)
    count = len(s.sql)
    lease.require_mode('shared')
    with pytest.raises(RegistryCatalogFenceError, match='upgrade'):
        lease.require_mode('exclusive')
    with pytest.raises(RegistryCatalogFenceError, match='fresh_session'):
        await begin(session=s, mode='exclusive')
    assert len(s.sql) == count


@pytest.mark.asyncio
async def test_exact_repeat_is_noop_and_new_scope_forbidden():
    s = FakeSession(); lease = await begin(session=s, mode='exclusive')
    lease.require_mode('shared')
    result = await lease.source_fences(source_fences=SOURCES)
    count = len(s.sql)
    assert await lease.source_fences(source_fences=tuple(reversed(SOURCES))) == result
    with pytest.raises(RegistryCatalogFenceError, match='expansion'):
        await lease.source_fences(source_fences=SOURCES[:1])
    with pytest.raises(RegistryCatalogFenceError, match='expansion'):
        await lease.action_lockset(source_fences=SOURCES, obligation_targets=TARGETS)
    assert len(s.sql) == count


@pytest.mark.asyncio
async def test_canonical_c_s_d_o_and_no_reverse_after_rows():
    s = FakeSession(); lease = await begin(session=s, mode='shared')
    result = await lease.action_lockset(source_fences=SOURCES, obligation_targets=TARGETS)
    statements = [x[0] for x in s.sql]
    keys = [params['key'] for _, params in s.sql if params and 'key' in params]
    assert keys == ['registry-source:v1:course:'+O, 'registry-source:v1:enrollment:'+E,
                    'registry-applicability:'+E+':frdo']
    assert 'pg_advisory_xact_lock_shared' in statements[3]
    assert statements[0] == 'SHOW transaction_isolation'
    assert statements[1] == "SELECT setting::bigint FROM pg_settings WHERE name = 'lock_timeout'"
    assert statements[2] == "SELECT set_config('lock_timeout', :value, true)"
    assert statements[4] == "SELECT set_config('lock_timeout', :value, true)"
    downstream = [i for i, sql in enumerate(statements) if 'hashtextextended' in sql]
    first_row_lock = next(i for i, sql in enumerate(statements) if 'FOR UPDATE' in sql)
    assert len(downstream) == 3
    assert all(4 < i < first_row_lock for i in downstream)
    assert 'FOR UPDATE' in statements[-1]
    count = len(s.sql)
    assert await lease.action_lockset(source_fences=SOURCES, obligation_targets=TARGETS) is result
    with pytest.raises(RegistryCatalogFenceError, match='expansion'):
        await lease.source_fences(source_fences=SOURCES)
    assert len(s.sql) == count


@pytest.mark.asyncio
async def test_evidence_does_not_survive_transaction():
    s = FakeSession(); lease = await begin(session=s, mode='shared')
    await s.rollback(); await s.begin()
    with pytest.raises(RegistryCatalogFenceError, match='inactive'):
        lease.require_mode('shared')


@pytest.mark.asyncio
async def test_failed_downstream_cannot_be_reused():
    s = FakeSession(); lease = await begin(session=s, mode='shared')
    s.fail_lock = asyncio.CancelledError()
    with pytest.raises(asyncio.CancelledError): await lease.source_fences(source_fences=SOURCES)
    with pytest.raises(RegistryCatalogFenceError, match='inactive'): lease.require_mode('shared')
    await s.rollback()


@pytest.mark.asyncio
async def test_invalid_mode_does_not_begin():
    s = FakeSession()
    with pytest.raises(RegistryCatalogFenceError): await begin(session=s, mode='upgrade')
    assert s.tx is None and s.sql == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    'initial,expected,changed',
    [
        (0, 5000, True),
        (1500, 1500, False),
        (2000, 2000, False),
        (5000, 5000, False),
        (10000, 5000, True),
    ],
)
@pytest.mark.parametrize('mode', ['shared', 'exclusive'])
async def test_catalog_timeout_preserves_existing_settings(initial, expected, changed, mode):
    s = FakeSession()
    s.lock_timeout_ms = initial
    lease = await begin(session=s, mode=mode)

    lease.require_session(s, mode)

    setting_writes = [
        params['value']
        for sql, params in s.sql
        if sql == "SELECT set_config('lock_timeout', :value, true)"
    ]

    assert setting_writes == (
        [f'{expected}ms', f'{initial}ms']
        if changed else []
    )

    assert s.lock_timeout_ms == initial
    assert s.rollbacks == 0
    assert s.tx.is_active

    await s.rollback()

    assert s.lock_timeout_ms == initial
    assert s.rollbacks == 1
    assert s.tx is None


class SyntheticDatabaseError(Exception):
    def __init__(self, sqlstate):
        self.sqlstate = sqlstate
        super().__init__('synthetic database error')


@pytest.mark.asyncio
@pytest.mark.parametrize('initial', [0, 1500, 10000])
async def test_catalog_timeout_maps_55p03_and_rolls_back(initial):
    s = FakeSession()
    s.lock_timeout_ms = initial

    failure = DBAPIError(
        'SELECT synthetic_lock',
        {},
        SyntheticDatabaseError('55P03'),
        False,
    )

    s.fail_lock = failure

    with pytest.raises(
        RegistryCatalogLockTimeout,
        match='registry.catalog_lock_timeout',
    ) as caught:
        await begin(session=s, mode='exclusive')

    assert caught.value.__cause__ is failure
    assert s.rollbacks == 1
    assert s.tx is None
    assert s.lock_timeout_ms == initial
    assert 'pg_advisory_xact_lock' in s.sql[-1][0]

    expected_length = 3 if initial == 1500 else 4

    assert len(s.sql) == expected_length


@pytest.mark.asyncio
@pytest.mark.parametrize('sqlstate', ['40P01', '57014', 'XX000'])
async def test_other_database_errors_are_not_masked(sqlstate):
    s = FakeSession()

    failure = DBAPIError(
        'SELECT synthetic_lock',
        {},
        SyntheticDatabaseError(sqlstate),
        False,
    )

    s.fail_lock = failure

    with pytest.raises(DBAPIError) as caught:
        await begin(session=s, mode='exclusive')

    assert caught.value is failure
    assert s.rollbacks == 1
    assert s.tx is None
    assert s.lock_timeout_ms == 0
    assert len(s.sql) == 4


@pytest.mark.asyncio
async def test_timeout_failure_allows_new_transaction_after_rollback():
    s = FakeSession()

    s.fail_lock = DBAPIError(
        'SELECT synthetic_lock',
        {},
        SyntheticDatabaseError('55P03'),
        False,
    )

    with pytest.raises(RegistryCatalogLockTimeout):
        await begin(session=s, mode='exclusive')

    assert s.tx is None
    assert s.rollbacks == 1

    s.fail_lock = None

    lease = await begin(session=s, mode='exclusive')
    lease.require_session(s, 'exclusive')

    assert s.tx.is_active
    assert s.lock_timeout_ms == 0

    await s.rollback()

    assert s.tx is None
    assert s.rollbacks == 2

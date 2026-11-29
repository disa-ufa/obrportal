"""Conservative factory-wide C fence. All application transactions participate.

Batch export takes exclusive C; ordinary factory transactions take shared C.
This deliberately serializes batches globally, including against source writers
that have not yet adopted per-source S/D/O. No SQL may precede this event.
A new transaction after COMMIT/ROLLBACK automatically obtains a new shared C.
Direct external SQL and sessions created outside the factory are not covered.
"""
from sqlalchemy import event, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

NAMESPACE = 0x4F425250
RESOURCE = 0x504F4C31
MODE_KEY = 'registry.catalog.begin_mode'

CATALOG_LOCK_TIMEOUT_MS = 5000


class RegistryCatalogLockTimeout(RuntimeError):
    """Catalog advisory lock could not be acquired in time."""

    def __init__(self):
        super().__init__("registry.catalog_lock_timeout")


def _is_catalog_lock_timeout(exc):
    original = exc.orig
    return (
        getattr(original, "sqlstate", None)
        or getattr(original, "pgcode", None)
    ) == "55P03"


def _bounded_timeout(current_ms):
    if current_ms > 0:
        return min(current_ms, CATALOG_LOCK_TIMEOUT_MS)
    return CATALOG_LOCK_TIMEOUT_MS


_READ_LOCK_TIMEOUT = text(
    "SELECT setting::bigint FROM pg_settings "
    "WHERE name = 'lock_timeout'"
)

_SET_LOCK_TIMEOUT = text(
    "SELECT set_config('lock_timeout', :value, true)"
)


def acquire_catalog_lock_sync(connection, mode):
    if mode not in {"shared", "exclusive"}:
        raise RuntimeError("registry.coordination_invalid_mode")

    current_ms = int(
        connection.execute(_READ_LOCK_TIMEOUT).scalar_one()
    )
    bounded_ms = _bounded_timeout(current_ms)

    if bounded_ms != current_ms:
        connection.execute(
            _SET_LOCK_TIMEOUT,
            {"value": f"{bounded_ms}ms"},
        )

    function = (
        "pg_advisory_xact_lock"
        if mode == "exclusive"
        else "pg_advisory_xact_lock_shared"
    )

    try:
        connection.execute(
            text(f"SELECT {function}(:namespace, :resource)"),
            {"namespace": NAMESPACE, "resource": RESOURCE},
        )
    except DBAPIError as exc:
        if _is_catalog_lock_timeout(exc):
            raise RegistryCatalogLockTimeout() from exc
        raise

    # Restore only after successful acquisition.
    # A failed transaction must be rolled back by its owner.
    if bounded_ms != current_ms:
        connection.execute(
            _SET_LOCK_TIMEOUT,
            {"value": f"{current_ms}ms"},
        )


async def acquire_catalog_lock_async(session, mode):
    if mode not in {"shared", "exclusive"}:
        raise RuntimeError("registry.coordination_invalid_mode")

    current_ms = int(
        (await session.execute(_READ_LOCK_TIMEOUT)).scalar_one()
    )
    bounded_ms = _bounded_timeout(current_ms)

    if bounded_ms != current_ms:
        await session.execute(
            _SET_LOCK_TIMEOUT,
            {"value": f"{bounded_ms}ms"},
        )

    function = (
        "pg_advisory_xact_lock"
        if mode == "exclusive"
        else "pg_advisory_xact_lock_shared"
    )

    try:
        await session.execute(
            text(f"SELECT {function}(:namespace, :resource)"),
            {"namespace": NAMESPACE, "resource": RESOURCE},
        )
    except DBAPIError as exc:
        if _is_catalog_lock_timeout(exc):
            raise RegistryCatalogLockTimeout() from exc
        raise

    if bounded_ms != current_ms:
        await session.execute(
            _SET_LOCK_TIMEOUT,
            {"value": f"{current_ms}ms"},
        )


class RegistryCoordinatedSession(Session):
    pass

@event.listens_for(RegistryCoordinatedSession, 'after_begin')
def coordinate_transaction(session, transaction, connection):
    if transaction.nested:
        return  # Outer transaction owns C through all savepoints.
    if connection.dialect.name != 'postgresql':
        raise RuntimeError('registry.coordination_postgresql_required')
    mode = session.info.pop(MODE_KEY, 'shared')
    if mode not in {'shared', 'exclusive'}:
        raise RuntimeError('registry.coordination_invalid_mode')
    level = connection.execute(text('SHOW transaction_isolation')).scalar_one()
    if str(level).lower().replace('_', ' ') != 'read committed':
        raise RuntimeError('registry.coordination_requires_read_committed')
    acquire_catalog_lock_sync(connection, mode)

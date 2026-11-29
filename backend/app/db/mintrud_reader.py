"""Dedicated LOGIN/pool for Mintrud GET data; never fall back in production."""
from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from app.core.config import settings
from app.services.mintrud_read_workspace import require_mintrud_read_workspace

_reader_engine = None
_reader_url = None
ROLE = 'obrportal_mintrud_reader'

def unavailable():
    return HTTPException(409, {'code':'mintrud.reader_connection_unverified',
        'message':'Подключение Минтруда только для чтения не подтверждено.'})

def validated_reader_url():
    secret = settings.mintrud_reader_database_url
    if (settings.environment != 'production' or not settings.mintrud_production_read_enabled
        or not secret or not settings.mintrud_production_read_host
        or settings.mintrud_production_read_role != ROLE):
        raise unavailable()
    try:
        url = make_url(secret.get_secret_value())
        if (url.drivername != 'postgresql+asyncpg' or url.database != 'obrportal'
            or url.username != ROLE or not url.password
            or url.host != settings.mintrud_production_read_host
            or url.port not in (None,5432) or set(url.query) - {'ssl'}
            or ('ssl' in url.query and url.query['ssl'] not in ('require','verify-ca','verify-full'))):
            raise ValueError('scope mismatch')
    except Exception:
        raise unavailable() from None
    return url

def reader_engine():
    global _reader_engine, _reader_url
    url = validated_reader_url()
    if _reader_engine is None:
        _reader_engine = create_async_engine(url, echo=False, hide_parameters=True,
            pool_pre_ping=True, pool_size=2, max_overflow=0, pool_timeout=5,
            connect_args={'timeout':5,'command_timeout':20,'server_settings':{
                'default_transaction_read_only':'on','search_path':'pg_catalog,public',
                'application_name':'obrportal-mintrud-reader'}})
        _reader_url = url
    elif _reader_url != url:
        raise unavailable()  # Changes require pool disposal/restart, never silently switch.
    return _reader_engine

async def dispose_reader_engine():
    global _reader_engine, _reader_url
    if _reader_engine is not None:
        await _reader_engine.dispose()
        _reader_engine = None
        _reader_url = None

async def mintrud_readonly_session():
    if settings.environment == 'local':
        from app.db.session import engine
        bind = engine
    else:
        bind = reader_engine()
    try:
        async with AsyncSession(bind,autoflush=False,expire_on_commit=False) as session:
            try:
                await session.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY'))
                await require_mintrud_read_workspace(session)
                yield session
            finally:
                await session.rollback()
    except SQLAlchemyError:
        raise unavailable() from None

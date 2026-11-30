"""Explicit read-only production scope; never authorizes writes or exports."""
from fastapi import HTTPException
from sqlalchemy import text
from app.core.config import settings

def deny():
    raise HTTPException(409, {'code': 'mintrud.read_workspace_unverified',
        'message': 'Среда просмотра Минтруда не подтверждена.'})

async def require_mintrud_read_workspace(session):
    if settings.environment == 'local':
        from app.services.mintrud_local_workflow import require_local_workspace
        return await require_local_workspace(session)
    url = session.get_bind().engine.url
    if (settings.environment != 'production' or not settings.mintrud_production_read_enabled
        or not settings.mintrud_production_read_host or settings.mintrud_production_read_role != 'obrportal_mintrud_reader'
        or url.drivername != 'postgresql+asyncpg' or url.database != 'obrportal'
        or url.host != settings.mintrud_production_read_host
        or url.username != settings.mintrud_production_read_role):
        deny()
    row = (await session.execute(text("SELECT current_database(), current_user, session_user, current_setting('transaction_read_only'), rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls OR EXISTS (SELECT 1 FROM pg_catalog.pg_auth_members m WHERE m.member=pg_roles.oid) OR EXISTS (SELECT 1 FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND c.relkind IN ('r','p','v','m','f') AND (c.relowner=pg_roles.oid OR has_table_privilege(current_user,c.oid,'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER') OR has_any_column_privilege(current_user,c.oid,'INSERT,UPDATE,REFERENCES'))) OR EXISTS (SELECT 1 FROM pg_catalog.pg_namespace n WHERE n.nspname NOT LIKE 'pg_temp_%' AND n.nspname NOT LIKE 'pg_toast%' AND has_schema_privilege(current_user,n.oid,'CREATE')) OR EXISTS (SELECT 1 FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND p.prosecdef AND has_function_privilege(current_user,p.oid,'EXECUTE')) FROM pg_catalog.pg_roles WHERE rolname=current_user"))).one()
    if tuple(row) != ('obrportal', settings.mintrud_production_read_role,
                       settings.mintrud_production_read_role, 'on', False):
        deny()
    revisions = (await session.execute(text('SELECT version_num FROM public.alembic_version'))).scalars().all()
    if revisions != ['20261117_enrollment_employment']:
        deny()

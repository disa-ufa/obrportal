"""Qualification-only Alembic environment. Never creates a database connection."""
from alembic import context

cfg = context.config
if context.is_offline_mode():
    raise RuntimeError('OFFLINE_SQL_NOT_SUPPORTED')
conn = cfg.attributes.get('connection')
if conn is None or not conn.in_transaction() or cfg.attributes.get('obrportal_private_bridge') != '5B3C2-ATOMIC':
    raise RuntimeError('EXTERNAL_ATOMIC_CONNECTION_REQUIRED')
context.configure(connection=conn, transactional_ddl=True, transaction_per_migration=False,
                  version_table_schema='public')
with context.begin_transaction():
    context.run_migrations()

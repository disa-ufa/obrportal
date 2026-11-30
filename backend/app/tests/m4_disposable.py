"""Explicit test-only opt-in; never contacts a database during collection."""
import os
import re
import sys
from urllib.parse import urlsplit
import pytest

def require_disposable(environ=None, *, platform=None, uid=None):
    env = os.environ if environ is None else environ
    if env.get('M45_INTEGRATION') != '1':
        pytest.skip('M4 dedicated disposable integration opt-in required', allow_module_level=True)
    # Additional opt-in for the isolated, loopback-only qualification runner.
    if 'M45_UNIFY_LOOPBACK_MARKER' in env:
        import json
        import socket
        from pathlib import Path
        marker = env['M45_UNIFY_LOOPBACK_MARKER']
        url = urlsplit(env.get('DATABASE_URL', ''))
        if (environ is not None or platform is not None or uid is not None
                or sys.platform != 'linux' or os.geteuid() != 0
                or not re.fullmatch(r'OBRPORTAL_UNIFY_M45_SYNTHETIC_ONLY_[0-9a-f]{12}_m45', marker)
                or url.scheme != 'postgresql+asyncpg' or url.username != 'm45'
                or url.hostname != '127.0.0.1' or url.port != 5432
                or url.path != '/m45' or url.query or url.fragment or not url.password
                or {name for _, name in socket.if_nameindex()} != {'lo'}
                or env.get('DOCUMENT_STORAGE_DIR') != '/private'
                or any(env.get(name) != 'false' for name in (
                    'PRODUCTION_EXPORTS_ENABLED', 'MINTRUD_PRODUCTION_READ_ENABLED',
                    'LOCAL_MINTRUD_XML_EXPORT_ENABLED', 'EMAIL_DELIVERY_ENABLED'))):
            raise RuntimeError('Unsafe loopback M4 disposable configuration')
        mounts = {}
        for line in Path('/proc/self/mountinfo').read_text().splitlines():
            left, right = line.split(' - ', 1)
            mounts[left.split()[4]] = (left.split()[5].split(','), right.split()[0])
        if ('ro' not in mounts.get('/', ([], ''))[0]
                or any(mounts.get(path, ([], ''))[1] != 'tmpfs'
                       for path in ('/private', '/harness', '/permission-fixtures', '/outside-synthetic', '/tmp'))):
            raise RuntimeError('Unsafe loopback M4 filesystem')
        proof = json.loads(Path('/harness/loopback-identity.json').read_text())
        if proof != {'marker': marker, 'database': 'm45', 'role': 'm45',
                     'server': '127.0.0.1', 'alembic_head': '20261126_membership_reopen_guard'}:
            raise RuntimeError('Unverified loopback M4 database identity')
        return
    url = urlsplit(env.get('DATABASE_URL', ''))
    if not (url.scheme == 'postgresql+asyncpg' and url.username == 'm45'
            and re.fullmatch(r'm45-[0-9a-f]{10}-pg', url.hostname or '')
            and url.port == 5432 and url.path == '/m45' and not url.query and not url.fragment):
        raise RuntimeError('Unsafe M4 disposable database configuration')
    effective_platform = sys.platform if platform is None else platform
    effective_uid = getattr(os, 'geteuid', lambda: -1)() if uid is None else uid
    if effective_platform != 'linux' or effective_uid != 0:
        raise RuntimeError('Dedicated M4 tests require Linux root runner with a private UID subprocess')

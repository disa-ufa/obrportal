#!/usr/bin/env python3
"""Target-specific, SELECT-only release gate; never applies ACL or migrations."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
POLICY_SHA256 = '5369a71115afd9e0dc09fb89c74ceae4eb9754d998220259f77dbf6636341446'
LOCAL_DOCKER_HOST = ('npipe:////./pipe/dockerDesktopLinuxEngine' if os.name == 'nt'
                     else 'unix:///var/run/docker.sock')


def identifier(value: str) -> str:
    if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,62}', value):
        raise argparse.ArgumentTypeError('Expected a plain SQL identifier')
    return value


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--database', required=True, type=identifier)
    p.add_argument('--connection-role', required=True, type=identifier)
    p.add_argument('--runtime-login', required=True, type=identifier)
    p.add_argument('--api-role', required=True, type=identifier)
    p.add_argument('--owner', required=True, type=identifier)
    p.add_argument('--schema', required=True, choices=['public'])
    p.add_argument('--expected-system-identifier', required=True)
    p.add_argument('--socket', default='/var/run/postgresql')
    p.add_argument('--container-id', help='Exact inspected PostgreSQL container ID, never a name')
    p.add_argument('--docker-host', default=LOCAL_DOCKER_HOST)
    p.add_argument('--report', type=Path)
    return p


def clean_environment() -> dict[str, str]:
    # Do not inherit DATABASE_URL, PGHOST, PGSERVICE, PGOPTIONS, or Docker context.
    # Local psql may use an explicitly provisioned protected passfile/password.
    return {k: v for k, v in os.environ.items()
            if (not k.startswith('PG') or k in ('PGPASSFILE', 'PGPASSWORD'))
            and k not in ('DATABASE_URL', 'DOCKER_HOST', 'DOCKER_CONTEXT', 'DOCKER_TLS_VERIFY', 'DOCKER_CERT_PATH')}


def execute(args: list[str], body: bytes | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(args, input=body, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, timeout=90, env=clean_environment())


def build_request(a: argparse.Namespace) -> tuple[list[str], bytes]:
    if not re.fullmatch(r'[0-9]{10,20}', a.expected_system_identifier):
        raise ValueError('INVALID_SYSTEM_IDENTIFIER')
    if not a.socket.startswith('/') or any(x in a.socket for x in ('\x00', '\n', '\r')):
        raise ValueError('UNIX_SOCKET_REQUIRED')
    if a.docker_host != LOCAL_DOCKER_HOST:
        raise ValueError('LOCAL_DOCKER_ENDPOINT_REQUIRED')
    if a.container_id and not re.fullmatch(r'[a-f0-9]{64}', a.container_id):
        raise ValueError('EXACT_CONTAINER_ID_REQUIRED')
    policy = (ROOT / 'scripts/competition_entry_acl.sql').read_bytes()
    if hashlib.sha256(policy).hexdigest() != POLICY_SHA256:
        raise ValueError('UNQUALIFIED_POLICY_CONTENT')
    prefix = br"""SET default_transaction_read_only=on;
BEGIN READ ONLY;
SELECT set_config('obrportal.verify_system_id', :'verify_system_id', true),
       set_config('obrportal.verify_connection_role', :'verify_connection_role', true),
       set_config('obrportal.verify_database', :'entry_db', true) \gset
DO $identity$
BEGIN
 IF current_database() <> current_setting('obrportal.verify_database')
    OR session_user <> current_setting('obrportal.verify_connection_role')
    OR current_user <> session_user
    OR inet_server_addr() IS NOT NULL
    OR (SELECT system_identifier::text FROM pg_control_system()) <>
       current_setting('obrportal.verify_system_id')
 THEN RAISE EXCEPTION 'TARGET_IDENTITY_MISMATCH'; END IF;
END
$identity$;
COMMIT;
"""
    args = ['psql', '-X', '-w', '-h', a.socket, '-U', a.connection_role,
            '-d', a.database, '-v', 'ON_ERROR_STOP=1', '-At',
            '-v', 'verify_system_id=' + a.expected_system_identifier,
            '-v', 'verify_connection_role=' + a.connection_role,
            '-v', 'entry_db=' + a.database, '-v', 'entry_login=' + a.runtime_login,
            '-v', 'entry_api_role=' + a.api_role, '-v', 'entry_owner=' + a.owner,
            '-v', 'entry_mode=verify', '-f', '-']
    if a.container_id:
        docker = ['docker', '--host', a.docker_host]
        probe = execute(docker + ['inspect', a.container_id])
        if probe.returncode:
            raise ValueError('TARGET_CONTAINER_UNAVAILABLE')
        c = json.loads(probe.stdout)[0]
        if c['Id'] != a.container_id or not c['State']['Running']:
            raise ValueError('TARGET_CONTAINER_IDENTITY_MISMATCH')
        args = docker + ['exec', '-i', a.container_id] + args
    return args, prefix + policy


def main(argv: list[str] | None = None) -> int:
    a = parser().parse_args(argv)
    result = {'RELEASE_ENTRY_ACL': 'FAIL', 'mode': 'verify', 'acl_applied': False,
              'policy_sha256': POLICY_SHA256, 'schema': a.schema}
    try:
        args, body = build_request(a)
        p = execute(args, body)
        if (p.returncode or b'ENTRY_RUNTIME_ACL=PASS' not in p.stdout
                or b'ACL_TRANSACTION=ROLLED_BACK' not in p.stdout
                or b'ACL_GRANTS_EXECUTED=' in p.stdout):
            raise ValueError('TARGET_ACL_VERIFICATION_FAILED')
        result['RELEASE_ENTRY_ACL'] = 'PASS'
        identity = [a.database, a.expected_system_identifier, a.connection_role,
                    a.runtime_login, a.api_role, a.owner, a.schema]
        result['verified_target_sha256'] = hashlib.sha256(json.dumps(identity).encode()).hexdigest()
    except (ValueError, KeyError, IndexError, OSError, subprocess.SubprocessError):
        # Never echo subprocess output, connection arguments, URLs or credentials.
        result['error'] = 'Target identity/permissions could not be verified; release refused'
    if a.report:
        a.report.parent.mkdir(parents=True, exist_ok=True)
        a.report.write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(result))
    return 0 if result['RELEASE_ENTRY_ACL'] == 'PASS' else 1


if __name__ == '__main__':
    sys.exit(main())

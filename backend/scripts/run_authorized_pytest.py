"""CLI-only child of ci_auth_postgres.py; launcher key arrives via private stdin.

No environment variable can install a trust anchor. The host launcher checks
container ownership, creates a fresh loopback-only PG and signs its attestation.
Ordinary pytest remains fail-closed without this launcher.
"""
import base64
import json
import os
from pathlib import Path
import sys
import tempfile
from types import MappingProxyType

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.tests import auth_pg_safety as safety


def main():
    request = json.loads(sys.stdin.buffer.read(65537))
    if set(request) != {'public_key', 'envelope', 'negative_envelopes', 'pytest_args'}:
        raise safety.StandSafetyError('launcher.invalid_request')
    key = base64.b64decode(request['public_key'], validate=True)
    keys = MappingProxyType({'disposable-host-launcher': key})
    safety.verify_envelope(request['envelope'], keys=keys)
    if safety.TRUSTED_LAUNCHER_KEYS:
        raise safety.StandSafetyError('launcher.trust_already_installed')
    import asyncio
    import pytest
    async def negative_identity_probes():
        for envelope in request['negative_envelopes']:
            grant = safety.verify_envelope(envelope, keys=keys)
            patch = pytest.MonkeyPatch()
            driver = safety.PostgresStandDriver(grant, patch)
            try:
                try:
                    await driver.check_identity()
                except safety.StandSafetyError as error:
                    assert str(error) in {'stand.server_marker_mismatch','stand.untrusted_server_attestation_function'}
                else:
                    raise AssertionError('WRONG_STAND_NOT_REJECTED')
            finally:
                await driver.dispose()
                patch.undo()
        assert len(request['negative_envelopes']) == 3
    asyncio.run(negative_identity_probes())
    tampered = {**request['envelope'], 'signature': base64.b64encode(bytes(64)).decode()}
    try:
        safety.verify_envelope(tampered, keys=keys)
    except safety.StandSafetyError as error:
        assert str(error) == 'stand.signature_invalid'
    else:
        raise AssertionError('BAD_SIGNATURE_NOT_REJECTED')
    print('AUTH_PG_WRONG_STAND_DENIALS=3/3; BAD_SIGNATURE_DENIAL=PASS', flush=True)
    safety.TRUSTED_LAUNCHER_KEYS = keys
    fd, filename = tempfile.mkstemp(prefix='obr-auth-manifest-', suffix='.json')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump(request['envelope'], stream)
        os.environ['OBR_AUTH_PG_TESTS'] = safety.AUTHORIZATION
        os.environ['OBR_AUTH_PG_STAND_MANIFEST'] = filename
        os.environ.pop('OBR_AUTH_PG_TEST_DATABASE_URL', None)
        import pytest
        return pytest.main(request['pytest_args'])
    finally:
        Path(filename).unlink()
        safety.TRUSTED_LAUNCHER_KEYS = MappingProxyType({})


if __name__ == '__main__':
    raise SystemExit(main())

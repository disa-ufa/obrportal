"""Pure mock-based stand-safety tests. No SQLAlchemy/app API/DB imports."""
import base64
import hashlib
import time

import pytest

from app.tests.auth_pg_safety import (
    AUTHORIZATION, CleanupUncertain, OwnedSchema, StandSafetyError,
    authorize_from_environment, check_live_identity, managed_stand,
    validate_payload, verify_envelope, check_schema_ownership, guard_engine_method,
)


def manifest_payload():
    nonce = "a" * 64
    now = int(time.time())
    return {
        "version": 1, "stand_nonce": nonce, "stand_marker": "b" * 64,
        "server_system_identifier": "123456789", "container_identity": "c" * 64,
        "database": "obr_auth_test_" + nonce[:32],
        "role": "obr_auth_role_" + nonce[:32],
        "database_owner": "obr_auth_role_" + nonce[:32],
        "launcher_owner_role": "independent_stand_owner",
        "dsn": "postgresql+asyncpg://obr_auth_role_" + nonce[:32]
               + ":synthetic-disposable@127.0.0.1:35432/obr_auth_test_" + nonce[:32],
        "issued_at": now - 1, "expires_at": now + 60,
        "attestation_definition_sha256": hashlib.sha256(b"audited definition").hexdigest(),
    }


def identity_evidence(payload):
    identity = {
        "database": payload["database"], "session_role": payload["role"],
        "current_role": payload["role"], "database_owner": payload["database_owner"],
        "memberships": 0, "superuser": False, "createdb": False, "createrole": False,
        "replication": False, "bypassrls": False, "inherit": False,
    }
    attestation = {key: payload[key] for key in
                   ("stand_nonce", "stand_marker", "server_system_identifier", "container_identity")}
    function = {"owner": payload["launcher_owner_role"], "security_definer": True,
                "configuration": ["search_path=pg_catalog"], "definition": "audited definition"}
    return identity, attestation, function


@pytest.mark.parametrize("flag", [None, "", "yes", "1"])
def test_missing_authorization_rejected_before_io(flag):
    env = {} if flag is None else {"OBR_AUTH_PG_TESTS": flag}
    with pytest.raises(StandSafetyError, match="authorization_missing"):
        authorize_from_environment(env)


def test_legacy_environment_dsn_cannot_be_fallback():
    with pytest.raises(StandSafetyError, match="legacy_environment_dsn_forbidden"):
        authorize_from_environment({"OBR_AUTH_PG_TESTS": AUTHORIZATION,
                                    "OBR_AUTH_PG_TEST_DATABASE_URL": "synthetic-forbidden"})


def test_unprovisioned_launcher_refuses_without_reading_manifest(monkeypatch):
    from app.tests import auth_pg_safety
    monkeypatch.setattr(auth_pg_safety, "TRUSTED_LAUNCHER_KEYS", {})
    with pytest.raises(StandSafetyError, match="independent_launcher_not_provisioned"):
        authorize_from_environment({"OBR_AUTH_PG_TESTS": AUTHORIZATION,
                                    "OBR_AUTH_PG_STAND_MANIFEST": "must-not-be-opened"})


def test_unknown_signing_key_rejected():
    envelope = {"key_id": "unknown", "signature": "", "payload": manifest_payload()}
    with pytest.raises(StandSafetyError, match="not_trusted"):
        verify_envelope(envelope, keys={})


def test_bad_signature_rejected_without_using_dsn():
    envelope = {"key_id": "test", "signature": base64.b64encode(b"s" * 64).decode(),
                "payload": manifest_payload()}
    def reject(*args):
        raise ValueError("synthetic invalid signature")
    with pytest.raises(StandSafetyError, match="signature_invalid"):
        verify_envelope(envelope, keys={"test": b"k" * 32}, verifier=reject)


def test_signature_verifier_receives_canonical_payload():
    payload = manifest_payload()
    envelope = {"key_id": "test", "signature": base64.b64encode(b"s" * 64).decode(), "payload": payload}
    observed = []
    grant = verify_envelope(envelope, keys={"test": b"k" * 32},
                            verifier=lambda *args: observed.append(args))
    assert grant.payload == payload
    assert len(observed) == 1 and observed[0][:2] == (b"k" * 32, b"s" * 64)
    assert b'"stand_marker"' in observed[0][2]
    assert "synthetic-disposable" not in repr(grant)


@pytest.mark.parametrize("key,value", [
    ("database", "production"), ("role", "postgres"), ("database_owner", "postgres"),
    ("stand_marker", "wrong"), ("expires_at", 1), ("issued_at", True),
    ("server_system_identifier", ""),
    ("dsn", "postgresql+asyncpg://postgres:forbidden@127.0.0.1:5432/production"),
])
def test_invalid_manifest_contract_rejected(key, value):
    payload = manifest_payload()
    payload[key] = value
    with pytest.raises(StandSafetyError):
        validate_payload(payload)


@pytest.mark.parametrize("key,value", [
    ("database", "wrong"), ("session_role", "wrong"), ("current_role", "wrong"),
    ("database_owner", "wrong"), ("superuser", True), ("createdb", True),
    ("createrole", True), ("replication", True), ("bypassrls", True), ("memberships", 1),
])
def test_wrong_live_database_or_role_rejected(key, value):
    payload = manifest_payload()
    identity, attestation, function = identity_evidence(payload)
    identity[key] = value
    with pytest.raises(StandSafetyError, match="database_identity_or_privileges"):
        check_live_identity(validate_payload(payload), identity, attestation, function)


@pytest.mark.parametrize("key", ["stand_nonce", "stand_marker", "server_system_identifier", "container_identity"])
def test_wrong_live_server_marker_rejected(key):
    payload = manifest_payload()
    identity, attestation, function = identity_evidence(payload)
    attestation[key] = "wrong"
    with pytest.raises(StandSafetyError, match="server_marker_mismatch"):
        check_live_identity(validate_payload(payload), identity, attestation, function)


def test_untrusted_attestation_definition_rejected():
    payload = manifest_payload()
    identity, attestation, function = identity_evidence(payload)
    function["definition"] = "foreign function"
    with pytest.raises(StandSafetyError, match="untrusted_server_attestation_function"):
        check_live_identity(validate_payload(payload), identity, attestation, function)


def test_verified_identity_source_contract():
    payload = manifest_payload()
    check_live_identity(validate_payload(payload), *identity_evidence(payload))


def test_unsigned_grant_refuses_before_importing_database_driver():
    from app.tests.auth_pg_safety import PostgresStandDriver
    with pytest.raises(StandSafetyError, match="verified_launcher_capability_required"):
        PostgresStandDriver(validate_payload(manifest_payload()), object())


@pytest.mark.parametrize("field,value", [("oid", 8), ("owner", "foreign"), ("marker", "foreign")])
def test_schema_ownership_mismatch_never_authorizes_cleanup(field, value):
    receipt = OwnedSchema("auth_synthetic", 7, "owner", "marker")
    row = {"oid": 7, "owner": "owner", "marker": "marker"}
    row[field] = value
    with pytest.raises(StandSafetyError, match="schema_ownership_changed"):
        check_schema_ownership(receipt, row)


@pytest.mark.parametrize("name", ["async_connect", "sync_connect", "sync_raw_connection"])
def test_engine_guard_rejects_foreign_bind_before_connect(name):
    owned, foreign = object(), object()
    calls = []
    def connect(engine, value):
        calls.append((engine, value))
        return "owned-result"
    guarded = guard_engine_method(owned, connect)
    with pytest.raises(StandSafetyError, match="foreign_engine_connection_forbidden"):
        guarded(foreign, name)
    assert calls == []
    assert guarded(owned, name) == "owned-result"
    assert calls == [(owned, name)]


class FakeDriver:
    def __init__(self, fail=None):
        self.fail = fail
        self.events = []
        self.sessions = object()
        self.creation_attempted = False
        self.receipt = OwnedSchema("auth_synthetic", 7, "synthetic-role", "unique-marker")
        self.error = RuntimeError("primary setup failure")

    async def check_identity(self):
        self.events.append("identity")
        if self.fail == "identity":
            raise self.error

    async def create_schema(self):
        self.events.append("create")
        self.creation_attempted = True
        if self.fail == "create":
            raise self.error
        return self.receipt

    async def create_tables(self, receipt):
        assert receipt is self.receipt
        self.events.append("tables")
        if self.fail == "tables":
            raise self.error

    async def close_sessions(self):
        self.events.append("close")
        if self.fail == "sessions":
            raise RuntimeError("session close failed")

    async def drop_owned_schema(self, receipt):
        assert receipt is self.receipt
        self.events.append("owned_cleanup")
        if self.fail == "cleanup":
            raise RuntimeError("cleanup failed")

    async def dispose(self):
        self.events.append("dispose")
        if self.fail == "dispose":
            raise RuntimeError("dispose failed")


@pytest.mark.asyncio
@pytest.mark.parametrize("point", ["identity", "create", "tables"])
async def test_setup_failure_preserves_primary_and_disposes(point):
    driver = FakeDriver(point)
    with pytest.raises(RuntimeError) as caught:
        async with managed_stand(driver):
            raise AssertionError("setup must not yield")
    assert caught.value is driver.error
    assert driver.events[-1] == "dispose"
    assert ("owned_cleanup" in driver.events) is (point == "tables")
    assert driver.lifecycle.creation_committed is (point == "tables")


@pytest.mark.asyncio
async def test_failed_schema_commit_never_drops_speculatively():
    driver = FakeDriver("create")
    with pytest.raises(RuntimeError):
        async with managed_stand(driver):
            pass
    assert "owned_cleanup" not in driver.events
    assert not driver.lifecycle.cleaned
    assert driver.lifecycle.cleanup_state == "CREATION_OUTCOME_UNKNOWN_NO_DROP"


@pytest.mark.asyncio
async def test_cleanup_error_does_not_replace_primary_test_error():
    driver = FakeDriver("cleanup")
    original = ValueError("original test error")
    with pytest.raises(ValueError) as caught:
        async with managed_stand(driver):
            raise original
    assert caught.value is original
    assert driver.events[-1] == "dispose"
    assert driver.lifecycle.cleanup_state == "UNCERTAIN"
    assert driver.lifecycle.errors == [("cleanup", "RuntimeError")]
    assert any("cleanup uncertain" in note for note in original.__notes__)


@pytest.mark.asyncio
async def test_cleanup_failure_without_primary_is_not_pass():
    driver = FakeDriver("cleanup")
    with pytest.raises(CleanupUncertain):
        async with managed_stand(driver):
            pass
    assert not driver.lifecycle.cleaned
    assert driver.events[-1] == "dispose"


@pytest.mark.asyncio
async def test_dispose_failure_preserves_primary():
    driver = FakeDriver("dispose")
    original = ValueError("original test error")
    with pytest.raises(ValueError) as caught:
        async with managed_stand(driver):
            raise original
    assert caught.value is original
    assert ("dispose", "RuntimeError") in driver.lifecycle.errors
    assert driver.lifecycle.cleanup_state == "UNCERTAIN"


@pytest.mark.asyncio
async def test_active_session_close_failure_prevents_drop():
    driver = FakeDriver("sessions")
    with pytest.raises(CleanupUncertain):
        async with managed_stand(driver):
            pass
    assert "owned_cleanup" not in driver.events
    assert driver.events[-1] == "dispose"


@pytest.mark.asyncio
async def test_successful_cleanup_is_owned_and_disposed():
    driver = FakeDriver()
    async with managed_stand(driver) as sessions:
        assert sessions is driver.sessions
    assert driver.events == ["identity", "create", "tables", "close", "owned_cleanup", "dispose"]
    assert driver.lifecycle.cleaned
    assert driver.lifecycle.cleanup_state == "VERIFIED_CLEAN"

"""Fail-closed test-stand capability and owned-resource lifecycle, not production.

No application, SQLAlchemy or network imports at module import time.
No stand is provisioned here. An independently audited launcher must sign an
expiring manifest. The default gate refuses before engine creation. R13.3 provisions an ephemeral
anchor only in the CLI child of the host-owned disposable launcher. Environment
variables cannot install a key or substitute the production DSN.
"""
from __future__ import annotations

import asyncio
import base64
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
import hashlib
import json
import os
from pathlib import Path
import re
from types import MappingProxyType
import time
from urllib.parse import unquote, urlsplit
import uuid


AUTHORIZATION = "EXPLICIT_ISOLATED_QUALIFICATION"
TRUSTED_LAUNCHER_KEYS = MappingProxyType({})  # CLI launcher only; never from env.
_VERIFIED_MANIFEST = object()
IO_TIMEOUT = 10
HEX64 = re.compile(r"[0-9a-f]{64}\Z")
HEX32 = re.compile(r"[0-9a-f]{32}\Z")


class StandSafetyError(RuntimeError):
    pass


class CleanupUncertain(RuntimeError):
    pass


@dataclass(frozen=True, repr=False)
class StandGrant:
    payload: dict
    _proof: object = field(default=None, repr=False, compare=False)

    def __repr__(self):
        return "StandGrant(<redacted signed stand capability>)"


def canonical_payload(payload):
    return json.dumps(payload, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False).encode("utf-8")


def verify_signature(key, signature, message):
    # Lazy import; the default empty trust store fails before reaching this.
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    Ed25519PublicKey.from_public_bytes(key).verify(signature, message)


def validate_payload(payload, *, now=None):
    now = time.time() if now is None else now
    if not isinstance(payload, dict) or payload.get("version") != 1:
        raise StandSafetyError("stand.manifest_version")
    required = {"version", "stand_nonce", "stand_marker", "server_system_identifier",
                "container_identity", "database", "role", "database_owner",
                "launcher_owner_role", "dsn", "issued_at", "expires_at",
                "attestation_definition_sha256"}
    if set(payload) != required:
        raise StandSafetyError("stand.manifest_fields")
    for key in ("stand_nonce", "stand_marker", "container_identity",
                "attestation_definition_sha256"):
        if not isinstance(payload[key], str) or not HEX64.fullmatch(payload[key]):
            raise StandSafetyError("stand.manifest_marker")
    issued, expiry = payload["issued_at"], payload["expires_at"]
    if (type(issued) is not int or type(expiry) is not int or issued > now
            or expiry <= now or expiry - issued > 3600):
        raise StandSafetyError("stand.expired_or_unbounded_manifest")
    if not re.fullmatch(r"[1-9][0-9]{0,24}", str(payload["server_system_identifier"])):
        raise StandSafetyError("stand.server_identity")
    suffix = payload["stand_nonce"][:32]
    if (payload["database"] != "obr_auth_test_" + suffix
            or payload["role"] != "obr_auth_role_" + suffix
            or payload["database_owner"] != payload["role"]
            or payload["launcher_owner_role"] == payload["role"]
            or not re.fullmatch(r"[a-z][a-z0-9_]{0,62}", payload["launcher_owner_role"])):
        raise StandSafetyError("stand.dedicated_database_or_role")
    try:
        url = urlsplit(payload["dsn"])
        valid = (url.scheme == "postgresql+asyncpg" and url.hostname == "127.0.0.1"
                 and url.port is not None and 1024 <= url.port <= 65535
                 and url.port != 5432 and not url.query and not url.fragment
                 and unquote(url.path[1:]) == payload["database"]
                 and unquote(url.username or "") == payload["role"]
                 and bool(url.password))
    except (TypeError, ValueError):
        valid = False
    if not valid:
        raise StandSafetyError("stand.dsn_not_signed_dedicated_endpoint")
    return StandGrant(MappingProxyType(dict(payload)))


def verify_envelope(envelope, *, keys=None,
                    verifier=verify_signature, now=None):
    if not isinstance(envelope, dict) or set(envelope) != {"key_id", "signature", "payload"}:
        raise StandSafetyError("stand.signature_envelope")
    key = (TRUSTED_LAUNCHER_KEYS if keys is None else keys).get(envelope["key_id"])
    if key is None:
        raise StandSafetyError("stand.independent_launcher_not_trusted")
    try:
        signature = base64.b64decode(envelope["signature"], validate=True)
        if len(signature) != 64:
            raise ValueError("signature length")
        verifier(key, signature, canonical_payload(envelope["payload"]))
    except Exception:
        raise StandSafetyError("stand.signature_invalid") from None
    validated = validate_payload(envelope["payload"], now=now)
    return StandGrant(validated.payload, _VERIFIED_MANIFEST)


def authorize_from_environment(environ=None):
    environ = os.environ if environ is None else environ
    if environ.get("OBR_AUTH_PG_TESTS") != AUTHORIZATION:
        raise StandSafetyError("stand.authorization_missing")
    if environ.get("OBR_AUTH_PG_TEST_DATABASE_URL"):
        raise StandSafetyError("stand.legacy_environment_dsn_forbidden")
    if not TRUSTED_LAUNCHER_KEYS:
        raise StandSafetyError("stand.independent_launcher_not_provisioned")
    value = environ.get("OBR_AUTH_PG_STAND_MANIFEST")
    if not value:
        raise StandSafetyError("stand.signed_manifest_required")
    path = Path(value)
    if not path.is_absolute() or path.is_symlink():
        raise StandSafetyError("stand.manifest_path")
    for parent in (path, *path.parents):
        info = parent.lstat()
        if getattr(info, "st_file_attributes", 0) & 0x400:
            raise StandSafetyError("stand.manifest_reparse")
    if not path.is_file() or path.stat().st_size > 65536:
        raise StandSafetyError("stand.manifest_size")
    return verify_envelope(json.loads(path.read_text(encoding="utf-8")))


def check_live_identity(grant, identity, attestation, function):
    """Check read-only DB evidence before any schema/table write."""
    p = grant.payload
    if (identity.get("database") != p["database"]
            or identity.get("session_role") != p["role"]
            or identity.get("current_role") != p["role"]
            or identity.get("database_owner") != p["database_owner"]
            or identity.get("memberships") != 0
            or any(identity.get(k) is not False for k in
                   ("superuser", "createdb", "createrole", "replication", "bypassrls", "inherit"))):
        raise StandSafetyError("stand.database_identity_or_privileges")
    expected = {k: p[k] for k in ("stand_nonce", "stand_marker",
                                "server_system_identifier", "container_identity")}
    if dict(attestation) != expected:
        raise StandSafetyError("stand.server_marker_mismatch")
    definition = function.get("definition", "")
    if (function.get("owner") != p["launcher_owner_role"]
            or function.get("security_definer") is not True
            or function.get("configuration") != ["search_path=pg_catalog"]
            or hashlib.sha256(definition.encode()).hexdigest()
            != p["attestation_definition_sha256"]):
        raise StandSafetyError("stand.untrusted_server_attestation_function")
    validate_payload(dict(p))  # Recheck expiration after connection/lock waits.


@dataclass(frozen=True)
class OwnedSchema:
    name: str
    oid: int
    owner: str
    marker: str


def check_schema_ownership(receipt, row):
    if (row["oid"], row["owner"], row["marker"]) != (
            receipt.oid, receipt.owner, receipt.marker):
        raise StandSafetyError("stand.schema_ownership_changed")


def guard_engine_method(expected_engine, method):
    def guarded(candidate, *args, **kwargs):
        if candidate is not expected_engine:
            raise StandSafetyError("stand.foreign_engine_connection_forbidden")
        return method(candidate, *args, **kwargs)
    return guarded


@dataclass
class Lifecycle:
    schema: OwnedSchema | None = None
    creation_committed: bool = False
    cleaned: bool = False
    cleanup_state: str = "NOT_CREATED"
    errors: list = field(default_factory=list)


@asynccontextmanager
async def managed_stand(driver):
    """Keep the primary setup/test exception; cleanup failures are independent.

    A receipt is returned only after committed schema creation. An ambiguous
    commit must never cause a speculative DROP. No unconditional DROP CASCADE.
    """
    state = Lifecycle()
    primary = None
    try:
        await asyncio.wait_for(driver.check_identity(), IO_TIMEOUT)
        state.schema = await asyncio.wait_for(driver.create_schema(), IO_TIMEOUT)
        state.creation_committed = True
        state.cleanup_state = "OWNED_SCHEMA"
        await asyncio.wait_for(driver.create_tables(state.schema), IO_TIMEOUT)
        yield driver.sessions
    except BaseException as exc:
        primary = exc
        raise
    finally:
        try:
            try:
                await asyncio.wait_for(driver.close_sessions(), IO_TIMEOUT)
            except BaseException as exc:
                state.errors.append(("sessions", type(exc).__name__))
            # Do not destroy resources while sessions may still be active.
            if state.creation_committed and not state.errors:
                try:
                    await asyncio.wait_for(driver.drop_owned_schema(state.schema), IO_TIMEOUT)
                    state.cleaned = True
                    state.cleanup_state = "VERIFIED_CLEAN"
                except BaseException as exc:
                    state.errors.append(("cleanup", type(exc).__name__, str(exc)) if isinstance(exc, StandSafetyError) else ("cleanup", type(exc).__name__))
            elif getattr(driver, "creation_attempted", False) and not state.creation_committed:
                state.cleanup_state = "CREATION_OUTCOME_UNKNOWN_NO_DROP"
        finally:
            try:
                await asyncio.wait_for(driver.dispose(), IO_TIMEOUT)
            except BaseException as exc:
                state.errors.append(("dispose", type(exc).__name__))
            if state.errors:
                state.cleanup_state = "UNCERTAIN"
            driver.lifecycle = state
            if state.errors:
                if primary is not None:
                    primary.add_note("auth PG cleanup uncertain: " + repr(state.errors))
                else:
                    raise CleanupUncertain(repr(state.errors))


class PostgresStandDriver:
    """Future isolated-stand adapter. Construct only after signed offline gate."""

    def __init__(self, grant, monkeypatch):
        if not isinstance(grant, StandGrant) or grant._proof is not _VERIFIED_MANIFEST:
            raise StandSafetyError("stand.verified_launcher_capability_required")
        validate_payload(dict(grant.payload))
        from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
        from app.services.registry_session_coordination import RegistryCoordinatedSession
        self.grant = grant
        self.monkeypatch = monkeypatch
        self.guards_installed = False
        self.schema = "auth_" + uuid.uuid4().hex
        self.marker = grant.payload["stand_marker"] + ":" + uuid.uuid4().hex
        self.engine = create_async_engine(
            grant.payload["dsn"], isolation_level="READ COMMITTED",
            connect_args={"server_settings": {"search_path": self.schema,
                                              "statement_timeout": "8000",
                                              "lock_timeout": "5000"}},
        )
        self.creation_attempted = False
        self.lifecycle = None
        self.tables = []
        self.active_sessions = set()
        tracked = self.active_sessions

        class TrackedSession(AsyncSession):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                tracked.add(self)

            async def close(self):
                await super().close()
                tracked.discard(self)

        self.sessions = async_sessionmaker(
            self.engine, expire_on_commit=False, class_=TrackedSession,
            sync_session_class=RegistryCoordinatedSession,
        )

    def _install_engine_guards(self):
        from sqlalchemy.engine import Engine
        from sqlalchemy.ext.asyncio import AsyncEngine
        if self.guards_installed:
            return
        # AsyncSession obtains connections through its synchronous Engine bind;
        # guarding AsyncEngine.connect alone does not protect Session execution.
        for owner, name, expected in (
            (AsyncEngine, "connect", self.engine),
            (Engine, "connect", self.engine.sync_engine),
            (Engine, "raw_connection", self.engine.sync_engine),
        ):
            self.monkeypatch.setattr(owner, name, guard_engine_method(expected, getattr(owner, name)))
        self.guards_installed = True

    async def _identity(self, connection):
        from sqlalchemy import text
        identity = (await connection.execute(text("""
            SELECT current_database() AS database, session_user AS session_role,
                   current_user AS current_role, pg_get_userbyid(d.datdba) AS database_owner,
                   r.rolsuper AS superuser, r.rolcreatedb AS createdb,
                   r.rolcreaterole AS createrole, r.rolreplication AS replication,
                   r.rolbypassrls AS bypassrls, r.rolinherit AS inherit,
                   (SELECT count(*) FROM pg_catalog.pg_auth_members m
                    WHERE m.member=r.oid) AS memberships
            FROM pg_catalog.pg_roles r, pg_catalog.pg_database d
            WHERE r.rolname=session_user AND d.datname=current_database()
        """))).mappings().one()
        function = (await connection.execute(text("""
            SELECT pg_get_functiondef(p.oid) AS definition,
                   pg_get_userbyid(p.proowner) AS owner,
                   p.prosecdef AS security_definer, p.proconfig AS configuration
            FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
            WHERE n.nspname='public' AND p.proname='obr_auth_stand_identity'
                  AND p.pronargs=0
        """))).mappings().one()
        # Verify the privileged function before calling it.
        p = self.grant.payload
        if (function["owner"] != p["launcher_owner_role"]
                or function["security_definer"] is not True
                or function["configuration"] != ["search_path=pg_catalog"]
                or hashlib.sha256(function["definition"].encode()).hexdigest()
                != p["attestation_definition_sha256"]):
            raise StandSafetyError("stand.untrusted_server_attestation_function")
        attestation = (await connection.execute(text(
            "SELECT * FROM public.obr_auth_stand_identity()"
        ))).mappings().one()
        check_live_identity(self.grant, identity, attestation, function)

    async def check_identity(self):
        # Install inside the managed lifecycle: even guard/setup errors dispose.
        self._install_engine_guards()
        async with self.engine.connect() as connection:
            await self._identity(connection)

    async def _owned(self, connection, receipt):
        from sqlalchemy import text
        await self._identity(connection)
        row = (await connection.execute(text("""
            SELECT n.oid, pg_get_userbyid(n.nspowner) AS owner,
                   obj_description(n.oid, 'pg_namespace') AS marker
            FROM pg_catalog.pg_namespace n WHERE n.nspname=:schema
        """), {"schema": receipt.name})).mappings().one()
        check_schema_ownership(receipt, row)

    async def create_schema(self):
        from sqlalchemy import text
        from sqlalchemy.schema import CreateSchema
        async with self.engine.begin() as connection:
            await self._identity(connection)
            self.creation_attempted = True
            await connection.execute(CreateSchema(self.schema))
            # Both values are generated hex identifiers, never environment SQL.
            await connection.execute(text(
                'COMMENT ON SCHEMA "' + self.schema + '" IS \'' + self.marker + "'"
            ))
            oid = (await connection.execute(text(
                "SELECT oid FROM pg_catalog.pg_namespace WHERE nspname=:schema"
            ), {"schema": self.schema})).scalar_one()
            receipt = OwnedSchema(self.schema, oid, self.grant.payload["role"], self.marker)
        return receipt  # Only after successful COMMIT, never in the context.

    async def create_tables(self, receipt):
        import app.db.base  # Registers models only; no production session engine.
        from app.models.base import Base
        seeds = {"users", "user_password_tokens", "roles", "permissions", "role_permissions",
                 "user_roles", "organizations", "audit_events", "import_batches", "import_rows",
                 "learner_profiles", "courses", "learning_groups", "enrollments",
                 "registry_obligations", "registry_applicability", "registry_applicability_events",
                 "document_records"}
        missing = seeds - set(Base.metadata.tables)
        if missing:
            raise StandSafetyError("stand.model_table_contract_missing:" + ",".join(sorted(missing)))
        selected = {Base.metadata.tables[name] for name in seeds}
        while True:
            related = {fk.column.table for table in selected for fk in table.foreign_keys}
            if related <= selected:
                break
            selected |= related
        self.tables = [table for table in Base.metadata.sorted_tables if table in selected]
        async with self.engine.begin() as connection:
            await self._owned(connection, receipt)
            await connection.run_sync(lambda c: Base.metadata.create_all(c, tables=self.tables))

    async def close_sessions(self):
        for session in tuple(self.active_sessions):
            await session.close()
        if self.active_sessions:
            raise CleanupUncertain("active sessions remain")

    async def drop_owned_schema(self, receipt):
        from sqlalchemy import text
        from sqlalchemy.schema import DropSchema
        from app.models.base import Base
        async with self.engine.begin() as connection:
            await self._owned(connection, receipt)
            objects = (await connection.execute(text("""
                SELECT c.relname, c.relkind::text AS relkind, pg_get_userbyid(c.relowner) AS owner
                FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
                WHERE n.nspname=:schema AND c.relkind IN ('r','p','v','m','S','f')
            """), {"schema": receipt.name})).mappings().all()
            allowed = {table.name for table in self.tables}
            if any(row["relname"] not in allowed or row["relkind"] not in ('r', 'p')
                   or row["owner"] != receipt.owner for row in objects):
                raise StandSafetyError("stand.unexpected_owned_schema_objects_no_drop:" + repr([(r["relname"], r["relkind"], r["owner"]) for r in objects]))
            await connection.run_sync(lambda c: Base.metadata.drop_all(c, tables=self.tables))
            await connection.execute(DropSchema(receipt.name, cascade=False))
        # Return only after a confirmed cleanup commit; failure remains UNCERTAIN.

    async def dispose(self):
        await self.engine.dispose()

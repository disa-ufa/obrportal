"""Real PostgreSQL auth regressions on a signed disposable CI stand.

Ordinary pytest refuses before connecting without the separately provisioned
launcher capability. Expectations cover current password-bound JWTs,
post-commit mail and conservative import-scope conflicts.
"""
import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
import uuid

import pytest

from app.core.security import create_access_token, get_password_hash, verify_password
from app.tests.auth_pg_safety import (
    PostgresStandDriver, StandSafetyError, authorize_from_environment, managed_stand,
)


@pytest.fixture
async def auth_pg_sessions(monkeypatch):
    # No settings.database_url, arbitrary-DSN fallback or engine before this gate.
    from app.api.v1 import admin  # Warm imports before timed concurrency barriers.
    grant = authorize_from_environment()
    driver = PostgresStandDriver(grant, monkeypatch)
    async with managed_stand(driver) as maker:
        maker.auth_pg_engine = driver.engine  # Observer uses only this test engine.
        from app.core.config import settings
        monkeypatch.setattr(settings, "email_delivery_enabled", False)
        yield maker


async def _wait_lock_wait(maker, task=None, timeout=3):
    """Observe an actual own-role PG lock wait, not sleep-based timing evidence.

    Raw test-engine observer deliberately does not obtain C through a Session:
    otherwise an exclusive-C holder could prevent observing its own waiters.
    """
    from sqlalchemy import text
    async def observe():
        async with maker.auth_pg_engine.connect() as connection:
            while True:
                if task is not None and task.done():
                    # Propagate endpoint/deadlock errors instead of counting them as waiting.
                    task.result()
                    raise AssertionError("operation completed before observed lock wait")
                count = (await connection.execute(text("""
                    SELECT count(*) FROM pg_catalog.pg_stat_activity
                    WHERE datname=current_database() AND usename=current_user
                      AND pid <> pg_backend_pid() AND wait_event_type='Lock'
                      AND cardinality(pg_blocking_pids(pid)) > 0
                """))).scalar_one()
                if count:
                    return
                await asyncio.sleep(.01)  # Polling only; DB evidence is the condition.
    await asyncio.wait_for(observe(), timeout)


async def _join(*tasks):
    try:
        return await asyncio.wait_for(asyncio.gather(*tasks), 8)
    finally:
        for task in tasks:
            if not task.done():
                task.cancel()
        # Only drain already surfaced/cancelled tasks; no retry or error-as-PASS.
        await asyncio.gather(*tasks, return_exceptions=True)


async def _admin_identity(maker):
    from sqlalchemy import select
    from app.models.user import User
    from app.models.role import Role, Permission, RolePermission, UserRole
    async with maker.begin() as session:
        user = User(email=uuid.uuid4().hex + "@example.invalid",
                    hashed_password=get_password_hash("synthetic-admin-password"),
                    is_active=True, is_email_verified=True)
        session.add(user)
        role = Role(code="auth-regression-" + uuid.uuid4().hex, name="Synthetic regression")
        session.add(role)
        await session.flush()
        for code in ("admin.users.write", "admin.users.read"):
            permission = (await session.execute(select(Permission).where(Permission.code == code))).scalar_one_or_none()
            if permission is None:
                permission = Permission(code=code, name=code)
                session.add(permission)
                await session.flush()
            session.add(RolePermission(role_id=role.id, permission_id=permission.id))
        session.add(UserRole(user_id=user.id, role_id=role.id))
        return user.id, create_access_token(user.id, hashed_password=user.hashed_password)


def _request():
    from starlette.requests import Request
    return Request({"type": "http", "headers": [], "client": ("127.0.0.1", 1234)})


async def _authorized(session, token):
    from app.api.v1.auth import get_current_user
    from app.api.v1.rbac import require_permission
    actor = await get_current_user(token=token, session=session)
    # Exercise the unchanged real authorization dependency, not an auth override.
    return await require_permission("admin.users.write")(current_user=actor, session=session)


async def _reset(maker, actor_token, target, password, ready=None, release=None):
    from app.api.v1.admin import reset_user_password
    from app.schemas.admin import AdminUserPasswordUpdate
    async with maker() as session:
        if ready is not None:
            ready.set()
        if release is not None:
            await asyncio.wait_for(release.wait(), 3)
        # Start barriers precede the first SQL/C acquisition. Waiting at a
        # barrier while holding exclusive C would manufacture a false cycle.
        actor = await _authorized(session, actor_token)
        return await reset_user_password(target, AdminUserPasswordUpdate(password=password),
                                         _request(), actor, session)


async def _issue(maker, target, purpose="password_reset"):
    from app.models.user import User
    from app.services.user_password_tokens import create_user_password_token
    async with maker.begin() as session:
        user = await session.get(User, target)
        result = await create_user_password_token(session, user=user, purpose=purpose,
                                                  delivery_target_email=user.email)
        return result.raw_token


async def _assert_changed(maker, target, accepted_passwords, old_token=None, audit_min=1):
    from sqlalchemy import select
    from app.models.user import User
    from app.models.audit_event import AuditEvent
    from app.models.user_password_token import UserPasswordToken
    async with maker() as session:
        user = await session.get(User, target)
        assert any(verify_password(password, user.hashed_password) for password in accepted_passwords)
        if old_token:
            assert (await session.get(UserPasswordToken, old_token)).used_at is not None
        audits = (await session.execute(select(AuditEvent).where(
            AuditEvent.entity_id == target,
            AuditEvent.action == "admin.user_password_reset",
        ))).scalars().all()
        assert len(audits) >= audit_min
        assert all(event.actor_user_id is not None for event in audits)


async def _import_batch(maker, users, actor):
    from app.models.import_batch import ImportBatch, ImportRow
    from app.models.role import Role
    from sqlalchemy import select
    async with maker.begin() as session:
        if (await session.execute(select(Role).where(Role.code == "learner_fl"))).scalar_one_or_none() is None:
            session.add(Role(code="learner_fl", name="Synthetic learner"))
        batch = ImportBatch(import_type="learner_roster", status="parsed", uploaded_by_user_id=actor,
                            total_rows=len(users), valid_rows=len(users), invalid_rows=0)
        session.add(batch)
        await session.flush()
        for number, (email, phone) in enumerate(users, 1):
            session.add(ImportRow(batch_id=batch.id, row_number=number, status="valid",
                                  normalized_data_json={"email": email, "phone": phone,
                                                        "full_name": "Synthetic learner",
                                                        "first_name": "Synthetic", "last_name": "Learner"},
                                  validation_errors_json=[]))
        return batch.id


async def _run_import(maker, batch_id, actor_token, monkeypatch):
    from app.services import registry_document_transaction as document
    from app.services.registry_import_transaction import get_registry_import_db, require_registry_import_user
    from app.api.v1.admin import apply_learner_import
    # Actual production lifecycle, bound explicitly to the isolated test factory.
    monkeypatch.setattr(document, "AsyncSessionLocal", maker)
    async with asynccontextmanager(get_registry_import_db)() as session:
        actor = await require_registry_import_user(token=actor_token, session=session)
        return await apply_learner_import(batch_id, _request(), actor, session)


@pytest.mark.asyncio
async def test_auth_pg_cross_admin_mutual_reset(auth_pg_sessions):
    maker = auth_pg_sessions
    a, ja = await _admin_identity(maker)
    b, jb = await _admin_identity(maker)
    from fastapi import HTTPException
    from app.models.user import User
    async with maker() as session:
        original = {uid: (await session.get(User, uid)).hashed_password for uid in (a, b)}
    ready_a, ready_b, release = asyncio.Event(), asyncio.Event(), asyncio.Event()
    async def attempt(token, target, password, ready):
        try:
            await _reset(maker, token, target, password, ready, release)
            return True
        except HTTPException as error:
            assert error.status_code == 401  # The other reset revoked this JWT.
            return False
    tasks = [asyncio.create_task(attempt(ja, b, "synthetic-cross-password-b", ready_a)),
             asyncio.create_task(attempt(jb, a, "synthetic-cross-password-a", ready_b))]
    try:
        await asyncio.wait_for(asyncio.gather(ready_a.wait(), ready_b.wait()), 3)
    finally:
        release.set()
    results = await _join(*tasks)
    # Password-bound JWTs make mutual success impossible. A revoked operator
    # must not mutate the target even if it authenticated before the C wait.
    assert sum(results) == 1
    for changed, target, password in zip(results, (b,a),
            ("synthetic-cross-password-b","synthetic-cross-password-a")):
        if changed:
            await _assert_changed(maker, target, [password])
        else:
            async with maker() as session:
                assert (await session.get(User, target)).hashed_password == original[target]



@pytest.mark.asyncio
async def test_auth_pg_self_admin_reset(auth_pg_sessions):
    maker = auth_pg_sessions
    actor, token = await _admin_identity(maker)
    await asyncio.wait_for(_reset(maker, token, actor, "synthetic-self-password"), 8)
    await _assert_changed(maker, actor, ["synthetic-self-password"])
    from app.api.v1.auth import get_current_user
    from fastapi import HTTPException
    async with maker() as session:
        with pytest.raises(HTTPException) as error:
            await get_current_user(token=token, session=session)
        assert error.value.status_code == 401


@pytest.mark.asyncio
async def test_auth_pg_two_admin_resets_same_target(auth_pg_sessions):
    maker = auth_pg_sessions
    _, ja = await _admin_identity(maker)
    _, jb = await _admin_identity(maker)
    uid, _, _, _, old_token = await _auth_pg_account(maker)
    start = asyncio.Event()
    tasks = [asyncio.create_task(_reset(maker, token, uid, password, release=start))
             for token, password in [(ja, "synthetic-concurrent-one"), (jb, "synthetic-concurrent-two")]]
    start.set()
    await _join(*tasks)
    await _assert_changed(maker, uid, ["synthetic-concurrent-one", "synthetic-concurrent-two"], old_token, 2)


@pytest.mark.asyncio
async def test_auth_pg_admin_reset_vs_issuance(auth_pg_sessions):
    maker = auth_pg_sessions
    _, admin_token = await _admin_identity(maker)
    uid, _, _, _, old_token = await _auth_pg_account(maker)
    await _join(asyncio.create_task(_reset(maker, admin_token, uid, "synthetic-admin-issuance")),
                asyncio.create_task(_issue(maker, uid)))
    await _assert_changed(maker, uid, ["synthetic-admin-issuance"], old_token)


@pytest.mark.asyncio
async def test_auth_pg_admin_reset_vs_self_service(auth_pg_sessions):
    from app.api.v1.auth import reset_password
    from app.schemas.auth import ResetPasswordRequest
    from fastapi import HTTPException
    maker = auth_pg_sessions
    _, admin_token = await _admin_identity(maker)
    uid, _, _, raw, old_token = await _auth_pg_account(maker)
    class Redis:
        async def eval(self, *args):
            return [1, 60]
    async def self_reset():
        async with maker() as session:
            try:
                return await reset_password(ResetPasswordRequest(token=raw, password="synthetic-self-race"),
                                             _request(), session, Redis())
            except HTTPException as error:
                assert error.status_code == 400  # Another credential writer may consume it first.
    await _join(asyncio.create_task(_reset(maker, admin_token, uid, "synthetic-admin-race")),
                asyncio.create_task(self_reset()))
    await _assert_changed(maker, uid, ["synthetic-admin-race", "synthetic-self-race"], old_token)


@pytest.mark.asyncio
async def test_auth_pg_email_changes_while_issuer_waits(auth_pg_sessions):
    from sqlalchemy import select
    from app.models.user import User
    from app.services.user_password_tokens import create_user_password_token
    maker = auth_pg_sessions
    uid, old_email, _, _, _ = await _auth_pg_account(maker)
    async with maker.begin() as holder, maker.begin() as issuer:
        stale = await issuer.get(User, uid)
        current = (await holder.execute(select(User).where(User.id == uid).with_for_update())).scalar_one()
        current.email = uuid.uuid4().hex + "@changed.invalid"
        await holder.flush()
        pending = asyncio.create_task(create_user_password_token(
            issuer, user=stale, purpose="password_reset", delivery_target_email=old_email))
        try:
            await _wait_lock_wait(maker, pending)
        finally:
            await holder.commit()
        with pytest.raises(ValueError):
            await asyncio.wait_for(pending, 5)


@pytest.mark.asyncio
@pytest.mark.parametrize("mutation", ["deactivate", "delete"])
async def test_auth_pg_account_removed_while_recovery_issuer_waits(auth_pg_sessions, mutation):
    from sqlalchemy import select
    from app.models.user import User
    from app.services.user_password_tokens import create_user_password_token
    maker = auth_pg_sessions
    uid, email, _, _, _ = await _auth_pg_account(maker)
    async with maker.begin() as holder, maker.begin() as issuer:
        stale = await issuer.get(User, uid)
        current = (await holder.execute(select(User).where(User.id == uid).with_for_update())).scalar_one()
        if mutation == "deactivate":
            current.is_active = False
        else:
            await holder.delete(current)
        await holder.flush()
        pending = asyncio.create_task(create_user_password_token(
            issuer, user=stale, purpose="password_reset", delivery_target_email=email))
        try:
            await _wait_lock_wait(maker, pending)
        finally:
            await holder.commit()
        with pytest.raises(ValueError):
            await asyncio.wait_for(pending, 5)


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["password", "permission"])
async def test_auth_pg_stale_actor_after_catalog_wait(auth_pg_sessions, change):
    from sqlalchemy import delete
    from app.models.user import User
    from app.models.role import UserRole
    from fastapi import HTTPException
    maker = auth_pg_sessions
    actor, token = await _admin_identity(maker)
    target, _, old_hash, _, _ = await _auth_pg_account(maker)
    from app.services.registry_catalog_policy_fence import begin_registry_catalog_policy_fence
    async with maker() as writer:
        await begin_registry_catalog_policy_fence(session=writer, mode="exclusive")
        pending = asyncio.create_task(_reset(maker, token, target, "synthetic-stale-actor"))
        try:
            await _wait_lock_wait(maker, pending)
            if change == "password":
                (await writer.get(User, actor)).hashed_password = get_password_hash("synthetic-revoked-actor")
            else:
                await writer.execute(delete(UserRole).where(UserRole.user_id == actor))
        finally:
            await writer.commit()
    with pytest.raises(HTTPException) as error:
        await asyncio.wait_for(pending, 5)
    assert error.value.status_code in {401, 403}
    async with maker() as session:
        assert (await session.get(User, target)).hashed_password == old_hash


@pytest.mark.asyncio
async def test_auth_pg_inactive_initial_setup_contract(auth_pg_sessions):
    from app.models.user import User
    from app.services.user_password_tokens import create_user_password_token
    maker = auth_pg_sessions
    async with maker.begin() as session:
        user = User(email=uuid.uuid4().hex + "@example.invalid", hashed_password="synthetic-unused-state",
                    is_active=False, is_email_verified=False)
        session.add(user)
        await session.flush()
        issued = await create_user_password_token(session, user=user, purpose="initial_password_setup",
                                                  delivery_target_email=user.email)
        assert issued.record.user_id == user.id
        assert issued.record.delivery_target_email == user.email
        assert issued.record.purpose == "initial_password_setup"


@pytest.mark.asyncio
async def test_auth_pg_admin_reset_vs_import(auth_pg_sessions, monkeypatch):
    from app.models.user import User
    maker = auth_pg_sessions
    a, token = await _admin_identity(maker)
    uid, email, _, _, old_token = await _auth_pg_account(maker)
    async with maker() as session:
        admin_email = (await session.get(User, a)).email
    batch = await _import_batch(maker, [(admin_email, "+79990000001"), (email, "+79990000002")], a)
    await _join(asyncio.create_task(_reset(maker, token, uid, "synthetic-admin-import")),
                asyncio.create_task(_run_import(maker, batch, token, monkeypatch)))
    await _assert_changed(maker, uid, ["synthetic-admin-import"], old_token)
    from app.models.import_batch import ImportBatch, ImportRow
    from sqlalchemy import select
    async with maker() as session:
        applied = await session.get(ImportBatch, batch)
        assert applied.status == "applied"
        rows = (await session.execute(select(ImportRow).where(ImportRow.batch_id == batch))).scalars().all()
        assert rows and all(row.status == "applied" for row in rows)


@pytest.mark.asyncio
async def test_auth_pg_overlapping_imports(auth_pg_sessions, monkeypatch):
    maker = auth_pg_sessions
    actor, token = await _admin_identity(maker)
    uid, email, _, _, _ = await _auth_pg_account(maker)
    from app.models.user import User
    async with maker() as session:
        admin_email = (await session.get(User, actor)).email
    first = await _import_batch(maker, [(admin_email, "+79990000003"), (email, "+79990000004")], actor)
    second = await _import_batch(maker, [(email, "+79990000004"), (admin_email, "+79990000003")], actor)
    from fastapi import HTTPException
    async def apply(batch):
        try:
            await _run_import(maker, batch, token, monkeypatch)
            return True
        except HTTPException as error:
            assert error.status_code == 409 and error.detail == "registry.import_scope_changed"
            return False
    results = await _join(asyncio.create_task(apply(first)), asyncio.create_task(apply(second)))
    assert any(results)
    from app.models.import_batch import ImportBatch, ImportRow
    from sqlalchemy import select
    async with maker() as session:
        for batch, applied in zip((first, second), results):
            row = await session.get(ImportBatch, batch)
            assert row.status == ("applied" if applied else "parsed")
            rows = (await session.execute(select(ImportRow).where(ImportRow.batch_id == batch))).scalars().all()
            assert len(rows) == 2
            assert all(r.status == ("applied" if applied else "valid") for r in rows)
        users = (await session.execute(select(User).where(User.email.in_([email,admin_email])))).scalars().all()
        assert len(users) == 2 and {u.id for u in users} == {actor,uid}



@pytest.mark.asyncio
async def test_auth_pg_invitation_vs_import(auth_pg_sessions, monkeypatch):
    from app.api.v1.admin import invite_user
    maker = auth_pg_sessions
    actor, token = await _admin_identity(maker)
    uid, email, _, _, _ = await _auth_pg_account(maker)
    batch = await _import_batch(maker, [(email, "+79990000005")], actor)
    async def invite():
        async with maker() as session:
            current = await _authorized(session, token)
            return await invite_user(uid, _request(), current, session)
    result = await _join(asyncio.create_task(invite()),
                         asyncio.create_task(_run_import(maker, batch, token, monkeypatch)))
    assert result[0].user_id == uid


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["registration", "resend"])
async def test_auth_pg_registration_resend_vs_setup_reset(auth_pg_sessions, operation):
    from sqlalchemy import select
    from app.models.role import Role
    from app.services.public_registration import (
        NormalizedPublicRegistrationData, prepare_public_registration,
        prepare_public_registration_resend,
    )
    from app.api.v1.auth import set_password
    from app.schemas.auth import SetPasswordRequest
    from fastapi import HTTPException
    maker = auth_pg_sessions
    data = NormalizedPublicRegistrationData(last_name="Synthetic", first_name="Learner",
                                             middle_name=None, email=uuid.uuid4().hex + "@example.invalid",
                                             phone=None)
    async with maker.begin() as session:
        if (await session.execute(select(Role).where(Role.code == "learner_fl"))).scalar_one_or_none() is None:
            session.add(Role(code="learner_fl", name="Synthetic learner"))
            await session.flush()
        prepared = await prepare_public_registration(session, data=data)
        uid, raw = prepared.user.id, prepared.created_token.raw_token
    class Redis:
        async def eval(self, *args):
            return [1, 60]
    async def registration():
        async with maker.begin() as session:
            if operation == "resend":
                return await prepare_public_registration_resend(session, email=data.email)
            return await prepare_public_registration(session, data=data)
    async def setup():
        async with maker() as session:
            try:
                return await set_password(SetPasswordRequest(token=raw, password="synthetic-setup-race"),
                                           _request(), session, Redis())
            except HTTPException as error:
                assert error.status_code == 400  # Legitimate token rotation may win.
    await _join(asyncio.create_task(registration()), asyncio.create_task(setup()))
    from app.models.user import User
    async with maker() as session:
        user = await session.get(User, uid)
        assert user.email == data.email
        assert user.hashed_password


@pytest.mark.asyncio
async def test_auth_pg_registry_user_fk_vs_reset(auth_pg_sessions, monkeypatch):
    from app.services import registry_document_transaction as document
    from app.models.document_record import DocumentRecord
    maker = auth_pg_sessions
    actor, token = await _admin_identity(maker)
    uid, _, _, _, old_token = await _auth_pg_account(maker)
    monkeypatch.setattr(document, "AsyncSessionLocal", maker)
    async def registry_write():
        async with asynccontextmanager(document.get_registry_document_db)() as session:
            current = await document.require_registry_document_user(token=token, session=session)
            await document.lock_document_sources(session=session, user_id=uid)
            record = DocumentRecord(user_id=uid, generated_by_user_id=current.id,
                                    document_number="AUTH-" + uuid.uuid4().hex,
                                    document_type="synthetic", title="Synthetic FK regression")
            session.add(record)
            await session.flush()
            await session.commit()
    await _join(asyncio.create_task(registry_write()),
                asyncio.create_task(_reset(maker, token, uid, "synthetic-registry-reset")))
    await _assert_changed(maker, uid, ["synthetic-registry-reset"], old_token)


@pytest.mark.asyncio
async def test_auth_pg_mail_failure_preserves_invitation_contract(auth_pg_sessions, monkeypatch):
    from types import SimpleNamespace
    from app.api.v1 import admin
    maker = auth_pg_sessions
    _, token = await _admin_identity(maker)
    uid, _, _, _, _ = await _auth_pg_account(maker)
    monkeypatch.setattr(admin, "send_password_setup_email", lambda **kwargs:
                        SimpleNamespace(sent=False, status="failed", detail="synthetic failure", error="smtp_not_accepted"))
    async with maker() as session:
        current = await _authorized(session, token)
        response = await admin.invite_user(uid, _request(), current, session)
    assert response.status == "created" and response.user_id == uid
    assert response.email_delivery_status == "failed" and response.setup_url


@pytest.mark.asyncio
async def test_auth_pg_precommit_audit_failure_never_sends_or_commits(auth_pg_sessions, monkeypatch):
    from types import SimpleNamespace
    from app.api.v1 import admin
    from app.models.user_password_token import UserPasswordToken
    from sqlalchemy import select
    maker = auth_pg_sessions
    _, token = await _admin_identity(maker)
    uid, _, _, _, old_token = await _auth_pg_account(maker)
    deliveries = []
    def sent(**kwargs):
        deliveries.append(kwargs)
        return SimpleNamespace(sent=True, status="sent", detail="synthetic", error=None)
    async def audit_failure(*args, **kwargs):
        raise RuntimeError("synthetic audit failure after transport")
    monkeypatch.setattr(admin, "send_password_setup_email", sent)
    monkeypatch.setattr(admin, "create_admin_audit_event", audit_failure)
    with pytest.raises(RuntimeError, match="after transport"):
        async with maker() as session:
            actor = await _authorized(session, token)
            await admin.invite_user(uid, _request(), actor, session)
    # Audit is required before committing the mail capability. No SMTP may
    # occur when that transaction fails; the old token stays untouched.
    assert deliveries == []
    async with maker() as session:
        rows = (await session.execute(select(UserPasswordToken).where(UserPasswordToken.user_id == uid))).scalars().all()
        assert len(rows) == 1 and rows[0].id == old_token and rows[0].used_at is None


async def _auth_pg_account(sessions, *, expires_delta=timedelta(minutes=10), purpose="password_reset"):
    import uuid
    from app.models.user import User
    from app.services.user_password_tokens import create_user_password_token
    async with sessions.begin() as session:
        user = User(email=uuid.uuid4().hex + "@example.invalid",
                    hashed_password=get_password_hash("synthetic-original-password"),
                    is_active=True, is_email_verified=True)
        session.add(user)
        await session.flush()
        issued = await create_user_password_token(session, user=user, purpose=purpose, expires_delta=expires_delta)
        return user.id, user.email, user.hashed_password, issued.raw_token, issued.record.id


@pytest.mark.asyncio
async def test_auth_pg_password_change_revokes_all_tokens_and_old_jwt(auth_pg_sessions):
    from app.api.v1.auth import _lock_password_reset_subject, get_current_user
    from app.models.user import User
    from app.models.user_password_token import UserPasswordToken
    from app.services.user_password_tokens import create_user_password_token, invalidate_all_user_password_tokens
    from fastapi import HTTPException
    maker = auth_pg_sessions
    uid, email, old_hash, raw, token_id = await _auth_pg_account(maker)
    old_jwt = create_access_token(uid, hashed_password=old_hash)
    async with maker.begin() as session:
        user = await session.get(User, uid)
        setup = await create_user_password_token(session, user=user, purpose="initial_password_setup")
        setup_id = setup.record.id
    async with maker.begin() as session:
        user, token = await _lock_password_reset_subject(session, raw)
        assert user and token
        user.hashed_password = get_password_hash("synthetic-new-password")
        await invalidate_all_user_password_tokens(session, user_id=uid)
    async with maker() as session:
        assert (await session.get(UserPasswordToken, token_id)).used_at is not None
        assert (await session.get(UserPasswordToken, setup_id)).used_at is not None
        user = await session.get(User, uid)
        assert verify_password("synthetic-new-password", user.hashed_password)
        with pytest.raises(HTTPException) as error:
            await get_current_user(token=old_jwt, session=session)
        assert error.value.status_code == 401
        fresh = create_access_token(uid, hashed_password=user.hashed_password)
        assert (await get_current_user(token=fresh, session=session)).id == uid


@pytest.mark.asyncio
async def test_auth_pg_double_consumption_serializes(auth_pg_sessions):
    import asyncio
    from app.api.v1.auth import _lock_password_reset_subject
    from app.services.user_password_tokens import invalidate_all_user_password_tokens
    maker = auth_pg_sessions
    uid, _, _, raw, _ = await _auth_pg_account(maker)
    held, release = asyncio.Event(), asyncio.Event()

    async def consume(first):
        async with maker.begin() as session:
            user, token = await _lock_password_reset_subject(session, raw)
            if token is None:
                return False
            if first:
                held.set()
                await release.wait()
            await invalidate_all_user_password_tokens(session, user_id=uid)
            return True

    first = asyncio.create_task(consume(True))
    await asyncio.wait_for(held.wait(), 5)
    second = asyncio.create_task(consume(False))
    try:
        await _wait_lock_wait(maker)
        assert not second.done()
    finally:
        release.set()
    assert await asyncio.wait_for(asyncio.gather(first, second), 5) == [True, False]


@pytest.mark.asyncio
async def test_auth_pg_issuance_reset_race(auth_pg_sessions):
    import asyncio
    from app.api.v1.auth import _lock_password_reset_subject
    from app.models.user import User
    from app.services.user_password_tokens import create_user_password_token
    maker = auth_pg_sessions
    uid, _, _, raw, _ = await _auth_pg_account(maker)
    async with maker.begin() as issuer:
        user = await issuer.get(User, uid)
        replacement = await create_user_password_token(issuer, user=user, purpose="password_reset")
        async def consume_old():
            async with maker.begin() as consumer:
                return await _lock_password_reset_subject(consumer, raw)
        pending = asyncio.create_task(consume_old())
        await _wait_lock_wait(maker)
        assert not pending.done()
    assert (await asyncio.wait_for(pending, 5))[1] is None
    async with maker() as session:
        assert (await _lock_password_reset_subject(session, replacement.raw_token))[1] is not None


@pytest.mark.asyncio
async def test_auth_pg_expiry_while_waiting(auth_pg_sessions):
    import asyncio
    from sqlalchemy import select
    from app.api.v1.auth import _lock_password_reset_subject
    from app.models.user import User
    maker = auth_pg_sessions
    uid, _, _, raw, _ = await _auth_pg_account(maker, expires_delta=timedelta(seconds=2))
    async with maker.begin() as holder:
        await holder.execute(select(User).where(User.id == uid).with_for_update())
        async def consume():
            async with maker() as session:
                return await _lock_password_reset_subject(session, raw)
        pending = asyncio.create_task(consume())
        await _wait_lock_wait(maker)
        assert not pending.done()
        await asyncio.sleep(2.1)  # Clock advancement after confirmed database lock wait.
    assert (await asyncio.wait_for(pending, 5))[1] is None


@pytest.mark.asyncio
async def test_auth_pg_password_change_rolls_back_atomically(auth_pg_sessions):
    from app.models.user import User
    from app.models.user_password_token import UserPasswordToken
    from app.api.v1.auth import _lock_password_reset_subject
    from app.services.user_password_tokens import invalidate_all_user_password_tokens
    maker = auth_pg_sessions
    uid, _, old_hash, raw, token_id = await _auth_pg_account(maker)
    with pytest.raises(RuntimeError, match="injected"):
        async with maker.begin() as session:
            user, token = await _lock_password_reset_subject(session, raw)
            assert token
            user.hashed_password = get_password_hash("synthetic-aborted-password")
            await invalidate_all_user_password_tokens(session, user_id=uid)
            raise RuntimeError("injected before commit")
    async with maker() as session:
        assert (await session.get(User, uid)).hashed_password == old_hash
        assert (await session.get(UserPasswordToken, token_id)).used_at is None


@pytest.mark.asyncio
async def test_auth_pg_admin_reset_race(auth_pg_sessions):
    import asyncio
    from starlette.requests import Request
    from app.api.v1 import admin
    from app.api.v1.auth import _lock_password_reset_subject
    from app.models.user import User
    from app.schemas.admin import AdminUserPasswordUpdate
    from sqlalchemy import select
    maker = auth_pg_sessions
    uid, _, _, raw, _ = await _auth_pg_account(maker)
    # Exercise an authorized administrator, not an ordinary recipient account.
    _, admin_jwt = await _admin_identity(maker)
    async with maker.begin() as holder:
        await holder.execute(select(User).where(User.id == uid).with_for_update())
        async def administrative_reset():
            async with maker() as session:
                actor = await _authorized(session, admin_jwt)
                return await admin.reset_user_password(
                    uid, AdminUserPasswordUpdate(password="synthetic-admin-new-password"),
                    Request({"type": "http", "headers": []}), actor, session)
        pending = asyncio.create_task(administrative_reset())
        await _wait_lock_wait(maker)
        assert not pending.done()
    await asyncio.wait_for(pending, 5)
    async with maker() as session:
        assert (await _lock_password_reset_subject(session, raw))[1] is None


@pytest.mark.asyncio
async def test_auth_pg_portal_me_permissions_and_admin_denial(auth_pg_sessions):
    import httpx
    from fastapi import FastAPI
    from app.api.v1 import auth, admin
    from app.db.session import get_db
    maker = auth_pg_sessions
    uid, email, _, _, _ = await _auth_pg_account(maker)
    app = FastAPI()
    app.include_router(auth.router, prefix="/api/v1")
    app.add_api_route("/password/{user_id}", admin.reset_user_password, methods=["POST"])
    async def isolated_db():
        async with maker() as session:
            yield session
    app.dependency_overrides[get_db] = isolated_db
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://synthetic.invalid") as client:
        response = await client.post("/api/v1/auth/login", json={"email": email, "password": "synthetic-original-password"})
        assert response.status_code == 200
        assert set(response.json()) == {"access_token", "token_type"}
        headers = {"Authorization": "Bearer " + response.json()["access_token"]}
        me = await client.get("/api/v1/auth/me", headers=headers)
        assert me.status_code == 200 and me.json()["id"] == uid
        permissions = await client.get("/api/v1/auth/me/permissions", headers=headers)
        assert permissions.status_code == 200
        assert permissions.json() == {"mintrud": {"read": False, "write": False}}
        denied = await client.post("/password/" + uid, headers=headers,
                                   json={"password": "synthetic-denied-password"})
        assert denied.status_code == 403


@pytest.mark.asyncio
async def test_auth_pg_setup_no_auto_login_or_secret_leak(auth_pg_sessions):
    from starlette.requests import Request
    from app.api.v1.auth import set_password
    from app.schemas.auth import SetPasswordRequest
    from app.models.audit_event import AuditEvent
    from sqlalchemy import select
    maker = auth_pg_sessions
    uid, _, old_hash, raw, _ = await _auth_pg_account(maker, purpose="initial_password_setup")
    class NoRedis:
        async def eval(self, *args):
            raise AssertionError("A valid setup token should not use the invalid-token limiter")
    async with maker() as session:
        result = await set_password(SetPasswordRequest(token=raw, password="synthetic-setup-password"),
                                    Request({"type": "http", "headers": []}), session, NoRedis())
        assert set(result.model_dump()) == {"status", "user_id", "email"}
        assert result.user_id == uid
        audits = (await session.execute(select(AuditEvent).where(AuditEvent.actor_user_id == uid))).scalars().all()
        serialized = repr([event.payload for event in audits])
        assert raw not in serialized and old_hash not in serialized
        from app.models.user import User
        assert (await session.get(User, uid)).hashed_password not in serialized
        assert "synthetic-setup-password" not in serialized

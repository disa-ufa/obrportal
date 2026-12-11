"""Deterministic mutual-reset regression: both JWTs authenticate before row locks."""
import asyncio
import secrets

import pytest
from fastapi import HTTPException

from app.tests.test_auth_transactions_pg import (
    _admin_identity, _authorized, _join, _request, auth_pg_sessions,
)


@pytest.mark.asyncio
async def test_auth_pg_mutual_reset_after_both_authorized(auth_pg_sessions):
    from app.api.v1.admin import reset_user_password
    from app.core.security import verify_password
    from app.models.user import User
    from app.schemas.admin import AdminUserPasswordUpdate

    maker = auth_pg_sessions
    a, ja = await _admin_identity(maker)
    b, jb = await _admin_identity(maker)
    async with maker() as session:
        before = {uid: (await session.get(User, uid)).hashed_password for uid in (a, b)}

    ready_a, ready_b, release = asyncio.Event(), asyncio.Event(), asyncio.Event()
    async def attempt(token, target, password, ready):
        async with maker() as session:
            # Both sessions hold shared catalog C. No writes or row locks yet.
            actor = await _authorized(session, token)
            ready.set()
            await asyncio.wait_for(release.wait(), 5)
            try:
                await reset_user_password(target, AdminUserPasswordUpdate(password=password),
                                          _request(), actor, session)
                return True
            except HTTPException as error:
                assert error.status_code == 401
                return False

    targets = (b, a)
    passwords = ("synthetic-authenticated-cross-b", "synthetic-authenticated-cross-a")
    tasks = [asyncio.create_task(attempt(ja, targets[0], passwords[0], ready_a)),
             asyncio.create_task(attempt(jb, targets[1], passwords[1], ready_b))]
    try:
        await asyncio.wait_for(asyncio.gather(ready_a.wait(), ready_b.wait()), 5)
        release.set()
        results = await _join(*tasks)
    finally:
        release.set()
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    assert sum(results) == 1
    async with maker() as session:
        for changed, target, password in zip(results, targets, passwords):
            user = await session.get(User, target)
            if changed:
                assert user.hashed_password != before[target]
                assert verify_password(password, user.hashed_password)
            else:
                assert user.hashed_password == before[target]


@pytest.mark.asyncio
async def test_auth_pg_authorized_admin_self_reset(auth_pg_sessions):
    from app.api.v1.admin import reset_user_password
    from app.api.v1.auth import get_current_user
    from app.core.security import verify_password
    from app.models.user import User
    from app.schemas.admin import AdminUserPasswordUpdate

    maker = auth_pg_sessions
    uid, jwt = await _admin_identity(maker)
    password = secrets.token_urlsafe(24)
    async with maker() as session:
        actor = await _authorized(session, jwt)
        await reset_user_password(uid, AdminUserPasswordUpdate(password=password),
                                  _request(), actor, session)
    async with maker() as session:
        user = await session.get(User, uid)
        assert verify_password(password, user.hashed_password)
        with pytest.raises(HTTPException) as error:
            await get_current_user(token=jwt, session=session)
        assert error.value.status_code == 401


@pytest.mark.asyncio
async def test_auth_pg_reset_rejects_unprivileged_direct_actor(auth_pg_sessions):
    from app.api.v1.admin import reset_user_password
    from app.api.v1.auth import get_current_user
    from app.core.security import create_access_token
    from app.models.user import User
    from app.schemas.admin import AdminUserPasswordUpdate
    from app.tests.test_auth_transactions_pg import _auth_pg_account

    maker = auth_pg_sessions
    uid, _, old_hash, _, _ = await _auth_pg_account(maker)
    jwt = create_access_token(uid, hashed_password=old_hash)
    async with maker() as session:
        actor = await get_current_user(token=jwt, session=session)
        with pytest.raises(HTTPException) as error:
            await reset_user_password(uid, AdminUserPasswordUpdate(password=secrets.token_urlsafe(24)),
                                      _request(), actor, session)
        assert error.value.status_code == 403
        assert not session.dirty
    async with maker() as session:
        assert (await session.get(User, uid)).hashed_password == old_hash
        assert (await get_current_user(token=jwt, session=session)).id == uid

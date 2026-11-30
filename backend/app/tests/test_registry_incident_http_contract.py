import inspect
from unittest.mock import AsyncMock, sentinel

import httpx
import pytest

from fastapi import FastAPI, HTTPException
from fastapi.routing import APIRoute

from app.main import app
from app.api.v1 import admin
from app.db.session import get_db

from app.services import registry_batch_transaction as batch

from app.services.registry_session_coordination import (
    RegistryCatalogLockTimeout,
    CATALOG_LOCK_TIMEOUT_MS,
)


def walk_dependencies(dependant):
    for child in dependant.dependencies:
        yield child
        yield from walk_dependencies(child)


def test_mintrud_approval_uses_one_exclusive_request_session():

    routes = [
        route for route in app.routes
        if isinstance(route, APIRoute)
        and route.endpoint is admin.approve_admin_mintrud_obligation
    ]

    assert len(routes) == 1

    route = routes[0]

    assert "POST" in route.methods

    signature = inspect.signature(route.endpoint)

    operation_session = (
        signature.parameters["session"].default.dependency
    )

    permission = (
        signature.parameters["current_user"].default.dependency
    )

    permission_session = (
        inspect.signature(permission)
        .parameters["session"].default.dependency
    )

    assert operation_session is batch.get_registry_batch_db
    assert permission_session is operation_session

    assert (
        inspect.getclosurevars(permission)
        .nonlocals["permission_code"]
        == "mintrud.approve"
    )

    dependencies = list(walk_dependencies(route.dependant))

    assert not any(dep.call is get_db for dep in dependencies)

    owners = [
        dep for dep in dependencies
        if dep.call is batch.get_registry_batch_db
    ]

    assert len(owners) == 2
    assert all(dep.use_cache for dep in owners)
    assert owners[0].cache_key == owners[1].cache_key


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "codes,allowed",
    [
        ({"mintrud.approve"}, True),
        ({"mintrud.export"}, False),
        ({"mintrud.approve", "mintrud.export"}, True),
        (set(), False),
        ({"frdo.approve"}, False),
    ],
)
async def test_mintrud_approval_permission_is_not_export_permission(
    monkeypatch, codes, allowed
):

    user_lookup = AsyncMock(return_value=sentinel.user)
    permission_lookup = AsyncMock(return_value=codes)

    monkeypatch.setattr(
        batch,
        "get_current_user",
        user_lookup,
    )

    monkeypatch.setattr(
        batch,
        "get_user_permission_codes",
        permission_lookup,
    )

    dependency = batch.require_registry_batch_permission(
        "mintrud.approve"
    )

    if allowed:

        result = await dependency(
            token="test-token",
            session=sentinel.session,
        )

        assert result is sentinel.user

    else:

        with pytest.raises(HTTPException) as caught:

            await dependency(
                token="test-token",
                session=sentinel.session,
            )

        assert caught.value.status_code == 403

    user_lookup.assert_awaited_once_with(
        token="test-token",
        session=sentinel.session,
    )

    permission_lookup.assert_awaited_once_with(
        sentinel.user,
        sentinel.session,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "scenario,expected",
    [
        ("catalog-timeout", 503),
        ("unauthorized", 401),
        ("forbidden", 403),
        ("business-conflict", 409),
        ("unrelated-error", 500),
        ("normal", 200),
    ],
)
async def test_catalog_timeout_http_contract(scenario, expected):

    assert CATALOG_LOCK_TIMEOUT_MS == 5000

    handler = app.exception_handlers.get(
        RegistryCatalogLockTimeout
    )

    assert handler is not None
    assert handler.__module__ == "app.main"

    probe = FastAPI()

    probe.add_exception_handler(
        RegistryCatalogLockTimeout,
        handler,
    )

    @probe.get("/test")
    async def endpoint():

        if scenario == "catalog-timeout":
            raise RegistryCatalogLockTimeout()

        if scenario == "unauthorized":
            raise HTTPException(status_code=401)

        if scenario == "forbidden":
            raise HTTPException(status_code=403)

        if scenario == "business-conflict":
            raise HTTPException(status_code=409)

        if scenario == "unrelated-error":
            raise RuntimeError("unrelated error")

        return {"ok": True}

    transport = httpx.ASGITransport(
        app=probe,
        raise_app_exceptions=False,
    )

    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://offline-test",
    ) as client:

        response = await client.get("/test")

    assert response.status_code == expected

    if expected == 503:

        assert response.headers["Retry-After"] == "5"

        assert response.headers["Cache-Control"] == "no-store"

        detail = response.json()["detail"]

        assert set(detail) == {"code", "message"}
        assert detail["code"] == "registry.catalog_lock_timeout"
        assert detail["message"]

    else:

        assert "Retry-After" not in response.headers

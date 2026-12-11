from __future__ import annotations

import secrets
from datetime import timedelta

from jose import jwt

from app.core.config import settings
from app.core.security import (
    ALGORITHM,
    create_access_token,
    decode_access_token,
    get_password_hash,
    verify_password,
)


def test_password_hash_roundtrip() -> None:
    password = secrets.token_urlsafe(24)

    hashed_password = get_password_hash(password)

    assert hashed_password
    assert hashed_password != password
    assert verify_password(password, hashed_password)
    assert not verify_password("wrong-password", hashed_password)


def test_access_token_roundtrip_contains_expected_claims() -> None:
    subject = "user-123"

    encoded_jwt = create_access_token(
        subject,
        expires_delta=timedelta(minutes=5),
        hashed_password="unit-fixture-hash",
    )

    payload = decode_access_token(encoded_jwt)

    assert payload is not None
    assert payload["sub"] == subject
    assert payload["type"] == "access"
    assert "exp" in payload


def test_decode_access_token_rejects_invalid_token() -> None:
    assert decode_access_token("not-a-jwt-token") is None


def test_decode_access_token_rejects_non_access_token() -> None:
    refresh_jwt = jwt.encode(
        {
            "sub": "user-123",
            "type": "refresh",
        },
        settings.secret_key,
        algorithm=ALGORITHM,
    )

    assert decode_access_token(refresh_jwt) is None


def test_decode_access_token_rejects_expired_token() -> None:
    expired_jwt = create_access_token(
        "expired-user",
        expires_delta=timedelta(seconds=-1),
        hashed_password="unit-fixture-hash",
    )

    assert decode_access_token(expired_jwt) is None


# C8.3A.6B.2: crypto-only tests; service/PG imports stay inside their tests.
import inspect
import pytest
from datetime import datetime, timezone
from app.core.security import access_token_matches_credentials


def _credential_payload():
    token = create_access_token("unit-subject", hashed_password="unit-stored-state")
    return jwt.decode(token, settings.secret_key, algorithms=[ALGORITHM])


@pytest.mark.parametrize("claim", ["sub", "exp", "type", "credential"])
def test_access_token_requires_each_claim(claim):
    payload = _credential_payload()
    payload.pop(claim)
    assert decode_access_token(jwt.encode(payload, settings.secret_key, algorithm=ALGORITHM)) is None


@pytest.mark.parametrize("value", [None, "", 42, "a" * 63, "A" * 64, "z" * 64])
def test_access_token_rejects_malformed_credential(value):
    payload = _credential_payload()
    payload["credential"] = value
    assert decode_access_token(jwt.encode(payload, settings.secret_key, algorithm=ALGORITHM)) is None


@pytest.mark.parametrize("claim,value", [
    ("sub", ""), ("sub", 123), ("exp", "9999999999"),
    ("exp", True), ("exp", None), ("type", "refresh"),
])
def test_access_token_rejects_incompatible_claims(claim, value):
    payload = _credential_payload()
    payload[claim] = value
    assert decode_access_token(jwt.encode(payload, settings.secret_key, algorithm=ALGORITHM)) is None


def test_access_token_rejects_wrong_signature():
    payload = _credential_payload()
    assert decode_access_token(jwt.encode(payload, secrets.token_urlsafe(48), algorithm=ALGORITHM)) is None


def test_credential_stamp_binds_subject_and_current_hash():
    payload = _credential_payload()
    assert access_token_matches_credentials(payload, subject="unit-subject", hashed_password="unit-stored-state")
    assert not access_token_matches_credentials(payload, subject="another-subject", hashed_password="unit-stored-state")
    assert not access_token_matches_credentials(payload, subject="unit-subject", hashed_password="changed-state")
    assert not access_token_matches_credentials(None, subject="unit-subject", hashed_password="unit-stored-state")
    assert "unit-stored-state" not in repr(payload)


def test_create_access_token_requires_explicit_password_state():
    parameter = inspect.signature(create_access_token).parameters["hashed_password"]
    assert parameter.kind == inspect.Parameter.KEYWORD_ONLY
    assert parameter.default is inspect.Parameter.empty
    with pytest.raises(ValueError):
        create_access_token("unit-subject", hashed_password="")


@pytest.mark.asyncio
async def test_password_token_issuance_locks_account_before_tokens():
    from types import SimpleNamespace
    from app.services import user_password_tokens as tokens

    class Session:
        def __init__(self, locked_user):
            self.locked_user = locked_user
            self.statements = []
            self.records = []
        async def execute(self, statement):
            self.statements.append(statement)
            if len(self.statements) == 1:
                return SimpleNamespace(
                    scalar_one_or_none=lambda: self.locked_user
                )
        def add(self, record):
            self.records.append(record)
        async def flush(self):
            pass
        async def commit(self):
            raise AssertionError("A shared helper must not commit")

    user = SimpleNamespace(id="unit-account", email="unit@example.invalid", is_active=True)
    session = Session(SimpleNamespace(**vars(user)))
    issued_at = datetime.now(timezone.utc)
    created = await tokens.create_user_password_token(session, user=user)
    assert session.statements[0].column_descriptions[0]["entity"] is tokens.User
    assert session.statements[0]._for_update_arg is not None
    assert session.statements[0].get_execution_options()["populate_existing"] is True
    assert len(session.statements) == 2
    assert session.statements[1].table.name == "user_password_tokens"
    assert created.record.purpose == tokens.USER_PASSWORD_TOKEN_PURPOSE_INITIAL_PASSWORD_SETUP
    assert created.record.token_hash != created.raw_token
    assert timedelta(days=7, seconds=-5) <= created.record.expires_at - issued_at <= timedelta(days=7, seconds=5)

    # Eligibility must be checked on the freshly locked database row.
    inactive = Session(SimpleNamespace(
        id=user.id, email=user.email, is_active=False
    ))
    with pytest.raises(
        ValueError, match="Password token subject changed or is no longer eligible"
    ):
        await tokens.create_user_password_token(
            inactive,
            user=user,
            purpose=tokens.USER_PASSWORD_TOKEN_PURPOSE_PASSWORD_RESET,
        )

    assert len(inactive.statements) == 1
    assert inactive.records == []


@pytest.mark.asyncio
async def test_reset_limiter_has_separate_namespace_and_preserves_registration_limit():
    from app.services import public_registration_rate_limit as limits

    class Redis:
        def __init__(self):
            self.counts = {}
        async def eval(self, script, number_of_keys, key, window):
            assert number_of_keys == 1
            self.counts[key] = self.counts.get(key, 0) + 1
            return [self.counts[key], window]

    redis = Redis()
    options = dict(scope=limits.PUBLIC_REGISTRATION_RATE_LIMIT_SCOPE_CLIENT,
                   identifier="unit-client", limit=1, window_seconds=60,
                   secret_key="unit-rate-limit-key")
    first = await limits.consume_public_registration_rate_limit(redis, **options)
    reset = await limits.consume_password_reset_rate_limit(redis, **options)
    second = await limits.consume_public_registration_rate_limit(redis, **options)
    denied_reset = await limits.consume_password_reset_rate_limit(redis, **options)
    assert first.allowed and reset.allowed
    assert not second.allowed and not denied_reset.allowed
    assert len(redis.counts) == 2


@pytest.mark.asyncio
async def test_reset_api_limiter_fails_closed_without_database():
    from fastapi import HTTPException
    from redis.exceptions import RedisError
    from starlette.requests import Request
    from app.api.v1.auth import reset_password
    from app.schemas.auth import ResetPasswordRequest
    class UnavailableRedis:
        async def eval(self, *args):
            raise RedisError("synthetic unavailable")
    with pytest.raises(HTTPException) as error:
        await reset_password(ResetPasswordRequest(token="synthetic-reset-token", password="synthetic-reset-password"),
                             Request({"type": "http", "headers": [], "client": ("127.0.0.1", 1234)}),
                             object(), UnavailableRedis())
    assert error.value.status_code == 503


@pytest.mark.asyncio
async def test_reset_api_limiter_denies_before_database(monkeypatch):
    from fastapi import HTTPException
    from starlette.requests import Request
    from app.api.v1.auth import reset_password
    from app.schemas.auth import ResetPasswordRequest
    monkeypatch.setattr(settings, "password_setup_rate_limit_client_max_attempts", 1)
    class LimitedRedis:
        async def eval(self, *args):
            return [2, 60]
    with pytest.raises(HTTPException) as error:
        await reset_password(ResetPasswordRequest(token="synthetic-reset-token", password="synthetic-reset-password"),
                             Request({"type": "http", "headers": [], "client": ("127.0.0.1", 1234)}),
                             object(), LimitedRedis())
    assert error.value.status_code == 429
    assert error.value.headers["Retry-After"] == "60"

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

import hashlib
import hmac
import json

from jose import JWTError, jwt
from passlib.context import CryptContext

from app.core.config import settings


ALGORITHM = "HS256"

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    return pwd_context.verify(plain_password, hashed_password)


def get_password_hash(password: str) -> str:
    return pwd_context.hash(password)


def _credential_stamp(
    subject: str,
    hashed_password: str,
) -> str:

    if not isinstance(subject, str) or not subject:
        raise ValueError("Invalid credential subject")

    if not isinstance(hashed_password, str) or not hashed_password:
        raise ValueError("Missing credential state")

    # Domain-separated keyed digest.
    # Neither the password nor its stored hash enters the JWT.

    material = (
        b"obrportal/access-credential/v1\x00"
        + json.dumps(
            [subject, hashed_password],
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
    )

    return hmac.new(
        settings.secret_key.encode("utf-8"),
        material,
        hashlib.sha256,
    ).hexdigest()


def _valid_credential_stamp(value: Any) -> bool:

    return (
        isinstance(value, str)
        and len(value) == 64
        and all(c in "0123456789abcdef" for c in value)
    )


def access_token_matches_credentials(
    payload: dict[str, Any],
    *,
    subject: str,
    hashed_password: str,
) -> bool:

    if not isinstance(payload, dict):
        return False

    stamp = payload.get("credential")

    if (
        payload.get("sub") != subject
        or not _valid_credential_stamp(stamp)
    ):
        return False

    expected = _credential_stamp(
        subject,
        hashed_password,
    )

    return hmac.compare_digest(stamp, expected)


def create_access_token(
    subject: str,
    expires_delta: timedelta | None = None,
    *,
    hashed_password: str,
) -> str:
    expire = datetime.now(timezone.utc) + (
        expires_delta
        if expires_delta is not None
        else timedelta(minutes=settings.access_token_expire_minutes)
    )

    payload: dict[str, Any] = {
        "sub": subject,
        "exp": expire,
        "type": "access",
        "credential": _credential_stamp(subject, hashed_password),
    }

    return jwt.encode(payload, settings.secret_key, algorithm=ALGORITHM)


def decode_access_token(token: str) -> dict[str, Any] | None:
    try:
        payload = jwt.decode(
            token,
            settings.secret_key,
            algorithms=[ALGORITHM],
            options={"verify_signature": True, "verify_exp": True},
        )
    except (JWTError, TypeError, ValueError):
        return None

    # D1: require the claims issued by this application, independent of jose defaults.
    if not isinstance(payload, dict):
        return None
    if not isinstance(payload.get("sub"), str) or not payload["sub"]:
        return None
    if payload.get("type") != "access":
        return None
    expiry = payload.get("exp")
    if type(expiry) is not int or expiry <= datetime.now(timezone.utc).timestamp():
        return None
    if not _valid_credential_stamp(payload.get("credential")):
        return None
    return payload

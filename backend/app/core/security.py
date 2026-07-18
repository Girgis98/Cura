from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from jwt import PyJWTError
from pwdlib import PasswordHash

from app.core.config import Settings, get_settings

_password_hash = PasswordHash.recommended()


class InvalidAccessTokenError(ValueError):
    """Raised when a bearer token cannot be accepted as an access token."""


def hash_password(password: str) -> str:
    return _password_hash.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    return _password_hash.verify(password, password_hash)


def create_access_token(*, user_id: str, settings: Settings | None = None) -> str:
    active_settings = settings or get_settings()
    now = datetime.now(UTC)
    expires_at = now + timedelta(minutes=active_settings.access_token_expire_minutes)
    payload = {
        "sub": user_id,
        "type": "access",
        "iat": now,
        "exp": expires_at,
        "iss": active_settings.jwt_issuer,
        "aud": active_settings.jwt_audience,
    }
    return jwt.encode(payload, active_settings.jwt_signing_key, algorithm="HS256")


def decode_access_token(token: str, settings: Settings | None = None) -> dict[str, Any]:
    active_settings = settings or get_settings()
    try:
        payload = jwt.decode(
            token,
            active_settings.jwt_signing_key,
            algorithms=["HS256"],
            audience=active_settings.jwt_audience,
            issuer=active_settings.jwt_issuer,
        )
    except PyJWTError as error:
        raise InvalidAccessTokenError from error

    subject = payload.get("sub")
    if payload.get("type") != "access" or not isinstance(subject, str) or not subject:
        raise InvalidAccessTokenError
    return payload

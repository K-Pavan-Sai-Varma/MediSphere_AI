"""Password hashing helpers."""

import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt
from pwdlib import PasswordHash
from pwdlib.exceptions import UnknownHashError

from app.core.config import get_settings


_password_hasher = PasswordHash.recommended()
_dummy_password_hash = _password_hasher.hash(secrets.token_urlsafe(32))


def hash_password(password: str) -> str:
    """Return a one-way Argon2 hash for a plain-text password."""

    return _password_hasher.hash(password)


def verify_password(password: str, hashed_password: str | None) -> bool:
    """Verify a password, using a dummy hash for unknown accounts."""

    candidate_hash = hashed_password or _dummy_password_hash
    try:
        is_valid = _password_hasher.verify(password, candidate_hash)
    except UnknownHashError:
        return False
    return hashed_password is not None and is_valid


def _jwt_configuration() -> tuple[str, str, int]:
    settings = get_settings()
    if settings.jwt_secret is None:
        raise RuntimeError("JWT_SECRET is not configured.")

    secret = settings.jwt_secret.get_secret_value()
    if len(secret.encode("utf-8")) < 32:
        raise RuntimeError("JWT_SECRET must contain at least 32 bytes.")

    return secret, settings.jwt_algorithm, settings.access_token_expire_minutes


def create_access_token(subject: str) -> str:
    """Create a signed access token with only a subject and time claims."""

    secret, algorithm, expires_in_minutes = _jwt_configuration()
    now = datetime.now(timezone.utc)
    payload: dict[str, Any] = {
        "sub": subject,
        "iat": now,
        "exp": now + timedelta(minutes=expires_in_minutes),
    }
    return jwt.encode(payload, secret, algorithm=algorithm)


def decode_access_token(token: str) -> dict[str, Any]:
    """Validate signature, expiration, and required access-token claims."""

    secret, algorithm, _ = _jwt_configuration()
    payload = jwt.decode(
        token,
        secret,
        algorithms=[algorithm],
        options={"require": ["sub", "iat", "exp"]},
    )
    subject = payload.get("sub")
    if not isinstance(subject, str) or not subject.isdecimal():
        raise jwt.InvalidTokenError("Invalid subject claim.")
    return payload

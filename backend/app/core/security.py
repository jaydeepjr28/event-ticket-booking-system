from datetime import datetime, timedelta, timezone
from typing import Any

import jwt
from pwdlib import PasswordHash
from pwdlib.exceptions import UnknownHashError

from app.core.config import get_settings

_password_hasher = PasswordHash.recommended()


class InvalidTokenError(Exception):
    """Raised when a JWT access token is invalid, malformed, or expired."""


def hash_password(password: str) -> str:
    """Hash a plaintext password using Argon2id."""
    return _password_hasher.hash(password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Verify a plaintext password against a stored password hash."""
    if not password_hash:
        return False
    try:
        return _password_hasher.verify(plain_password, password_hash)
    except (UnknownHashError, ValueError):
        return False


def create_access_token(
    *,
    user_id: int,
    role: str,
    secret_key: str | None = None,
    algorithm: str | None = None,
    expires_delta: timedelta | None = None,
) -> str:
    """Create a signed JWT access token containing user identity, role, and expiration."""
    settings = get_settings()
    resolved_secret = secret_key or settings.jwt_secret_key
    resolved_algorithm = algorithm or settings.jwt_algorithm

    now = datetime.now(timezone.utc)
    delta = (
        expires_delta
        if expires_delta is not None
        else timedelta(minutes=settings.jwt_access_token_expire_minutes)
    )
    expire = now + delta

    payload: dict[str, Any] = {
        "sub": str(user_id),
        "role": role,
        "type": "access",
        "iat": now,
        "exp": expire,
    }
    return jwt.encode(payload, resolved_secret, algorithm=resolved_algorithm)


def decode_access_token(
    token: str,
    *,
    secret_key: str | None = None,
    algorithm: str | None = None,
) -> dict[str, Any]:
    """Decode and validate a signed JWT access token."""
    settings = get_settings()
    resolved_secret = secret_key or settings.jwt_secret_key
    resolved_algorithm = algorithm or settings.jwt_algorithm

    try:
        payload = jwt.decode(
            token,
            resolved_secret,
            algorithms=[resolved_algorithm],
            options={"require": ["sub", "exp"]},
        )
    except jwt.PyJWTError as exc:
        raise InvalidTokenError("Invalid or expired access token") from exc

    if payload.get("type") != "access":
        raise InvalidTokenError("Invalid token type")

    return payload

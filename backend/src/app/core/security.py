"""Cryptographic security primitives: Argon2id hashing, JWT, and refresh token hashing."""

import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from pwdlib import PasswordHash

from app.core.config import Settings, get_settings

_password_hasher = PasswordHash.recommended()


class InvalidTokenError(Exception):
    """Raised when an access token is invalid, malformed, or expired."""


def hash_password(plain_password: str) -> str:
    """Hash a plaintext password using Argon2id."""
    return _password_hasher.hash(plain_password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Verify a plaintext password against a stored Argon2id hash."""
    return _password_hasher.verify(plain_password, password_hash)


def generate_refresh_token() -> str:
    """Generate a cryptographically random opaque refresh token."""
    return secrets.token_urlsafe(48)


def hash_refresh_token(refresh_token: str) -> str:
    """Compute a deterministic SHA-256 hex digest of an opaque refresh token."""
    return hashlib.sha256(refresh_token.encode("utf-8")).hexdigest()


def create_access_token(
    *,
    user_id: uuid.UUID,
    session_id: uuid.UUID,
    role: str,
    organization_id: uuid.UUID,
    store_id: uuid.UUID | None,
    settings: Settings | None = None,
) -> str:
    """Create a short-lived signed JWT access token.

    Note: role, org_id, and store_id claims are informational only; protected endpoints
    always treat the database User row as authoritative.
    """
    cfg = settings or get_settings()
    now = datetime.now(UTC)
    exp = now + timedelta(minutes=cfg.access_token_ttl_minutes)
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "sid": str(session_id),
        "jti": str(uuid.uuid4()),
        "role": role,
        "org_id": str(organization_id),
        "store_id": str(store_id) if store_id is not None else None,
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }
    return jwt.encode(payload, cfg.jwt_secret_key, algorithm=cfg.jwt_algorithm)


def decode_access_token(token: str, settings: Settings | None = None) -> dict[str, Any]:
    """Validate JWT signature and expiry, returning decoded claims."""
    cfg = settings or get_settings()
    try:
        decoded: dict[str, Any] = jwt.decode(
            token,
            cfg.jwt_secret_key,
            algorithms=[cfg.jwt_algorithm],
            options={"require": ["sub", "sid", "jti", "iat", "exp"]},
        )
    except jwt.PyJWTError as exc:
        raise InvalidTokenError("Access token is invalid or expired.") from exc
    return decoded


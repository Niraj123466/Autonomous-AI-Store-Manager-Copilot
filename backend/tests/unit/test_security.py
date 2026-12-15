"""Unit tests for Argon2id hashing, JWT validation, refresh hashing, and strict schemas."""

import uuid
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.core.security import (
    InvalidTokenError,
    create_access_token,
    decode_access_token,
    generate_refresh_token,
    hash_password,
    hash_refresh_token,
    verify_password,
)
from app.schemas.common import StrictRequestModel


def test_argon2id_hash_and_verify() -> None:
    hashed = hash_password("StrongPass!123")
    assert hashed.startswith("$argon2id$")
    assert verify_password("StrongPass!123", hashed) is True
    assert verify_password("WrongPass!123", hashed) is False


def test_refresh_token_generation_and_hashing() -> None:
    raw_1 = generate_refresh_token()
    raw_2 = generate_refresh_token()
    assert raw_1 != raw_2
    assert len(hash_refresh_token(raw_1)) == 64
    assert hash_refresh_token(raw_1) == hash_refresh_token(raw_1)
    assert hash_refresh_token(raw_1) != hash_refresh_token(raw_2)


def test_jwt_create_and_decode_success() -> None:
    settings = Settings(jwt_secret_key="test-secret-key-at-least-32-bytes-long")
    user_id = uuid.uuid4()
    session_id = uuid.uuid4()
    org_id = uuid.uuid4()
    store_id = uuid.uuid4()

    token = create_access_token(
        user_id=user_id,
        session_id=session_id,
        role="Manager",
        organization_id=org_id,
        store_id=store_id,
        settings=settings,
    )
    claims = decode_access_token(token, settings=settings)
    assert claims["sub"] == str(user_id)
    assert claims["sid"] == str(session_id)
    assert claims["role"] == "Manager"
    assert claims["org_id"] == str(org_id)
    assert claims["store_id"] == str(store_id)


def test_jwt_rejects_tampered_signature() -> None:
    settings = Settings(jwt_secret_key="test-secret-key-at-least-32-bytes-long")
    wrong_settings = Settings(jwt_secret_key="different-secret-key-at-least-32-bytes")
    token = create_access_token(
        user_id=uuid.uuid4(),
        session_id=uuid.uuid4(),
        role="Manager",
        organization_id=uuid.uuid4(),
        store_id=uuid.uuid4(),
        settings=settings,
    )
    with pytest.raises(InvalidTokenError):
        decode_access_token(token, settings=wrong_settings)


def test_jwt_rejects_expired_token() -> None:
    settings = Settings(jwt_secret_key="test-secret-key-at-least-32-bytes-long")
    past = datetime.now(UTC) - timedelta(minutes=5)
    expired_token = jwt.encode(
        {
            "sub": str(uuid.uuid4()),
            "sid": str(uuid.uuid4()),
            "jti": str(uuid.uuid4()),
            "iat": int((past - timedelta(minutes=15)).timestamp()),
            "exp": int(past.timestamp()),
        },
        settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
    )
    with pytest.raises(InvalidTokenError):
        decode_access_token(expired_token, settings=settings)


def test_strict_request_model_rejects_extra_fields() -> None:
    class SamplePayload(StrictRequestModel):
        name: str

    with pytest.raises(ValidationError):
        SamplePayload.model_validate({"name": "Manager", "role": "Administrator"})


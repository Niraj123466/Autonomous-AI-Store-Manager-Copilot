"""Unit tests for CredentialVault encryption, env_ref, key versioning, and rotation."""

import pytest
from cryptography.fernet import Fernet

from app.adapters.exceptions import MCPValidationError, MissingSecretError
from app.core.config import Settings
from app.services.mcp_credentials import CredentialVault


def test_encrypt_decrypt_and_redact(monkeypatch: pytest.MonkeyPatch) -> None:
    key1 = Fernet.generate_key().decode("utf-8")
    settings = Settings(mcp_credentials_encryption_key=f"v1:{key1}")
    vault = CredentialVault(settings)

    sealed = vault.validate_and_seal(
        auth_type="bearer",
        secret_mode="encrypted_db",
        secret_value="super-secret-token",
    )
    assert sealed["ciphertext"] != "super-secret-token"
    assert sealed["key_version"] == "v1"
    assert vault.resolve_headers(sealed) == {"Authorization": "Bearer super-secret-token"}

    redacted = vault.redact(sealed)
    assert "ciphertext" not in redacted
    assert redacted["has_secret"] is True
    assert redacted["key_version"] == "v1"


def test_key_rotation_with_multifernet() -> None:
    old_key = Fernet.generate_key().decode("utf-8")
    new_key = Fernet.generate_key().decode("utf-8")

    old_vault = CredentialVault(Settings(mcp_credentials_encryption_key=f"v1:{old_key}"))
    sealed_v1 = old_vault.validate_and_seal(
        auth_type="api_key",
        secret_mode="encrypted_db",
        secret_value="my-api-key",
        header_name="X-API-Key",
    )

    rotated_vault = CredentialVault(
        Settings(
            mcp_credentials_encryption_key=f"v2:{new_key}",
            mcp_credentials_previous_keys=f"v1:{old_key}",
        )
    )
    assert rotated_vault.resolve_headers(sealed_v1) == {"X-API-Key": "my-api-key"}

    sealed_v2, changed = rotated_vault.rotate_auth_config(sealed_v1)
    assert changed is True
    assert sealed_v2["key_version"] == "v2"
    assert rotated_vault.resolve_headers(sealed_v2) == {"X-API-Key": "my-api-key"}


def test_env_ref_resolution_and_missing_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    vault = CredentialVault(Settings())
    sealed = vault.validate_and_seal(
        auth_type="bearer",
        secret_mode="env_ref",
        env_var_name="TEST_MCP_TOKEN_XYZ",
    )
    with pytest.raises(MissingSecretError):
        vault.resolve_headers(sealed)

    monkeypatch.setenv("TEST_MCP_TOKEN_XYZ", "env-token-123")
    assert vault.resolve_headers(sealed) == {"Authorization": "Bearer env-token-123"}


def test_auth_secret_matrix_and_forbidden_headers() -> None:
    vault = CredentialVault(Settings())
    with pytest.raises(MCPValidationError):
        vault.validate_and_seal(auth_type="none", secret_mode="env_ref", env_var_name="ABC_TOKEN")
    with pytest.raises(MCPValidationError):
        vault.validate_and_seal(auth_type="bearer", secret_mode="none")
    with pytest.raises(MCPValidationError):
        vault.validate_and_seal(
            auth_type="api_key",
            secret_mode="env_ref",
            env_var_name="ABC_TOKEN",
            header_name="Host",
        )
    with pytest.raises(MCPValidationError):
        vault.validate_and_seal(
            auth_type="bearer",
            secret_mode="encrypted_db",
            secret_value="x",
            allow_encrypted_db=False,
        )


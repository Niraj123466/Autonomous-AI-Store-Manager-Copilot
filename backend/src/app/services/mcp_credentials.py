"""Credential encryption, env-var resolution, key versioning, and rotation for MCP servers."""

import os
import re
from dataclasses import dataclass
from typing import Any

from cryptography.fernet import Fernet, InvalidToken, MultiFernet

from app.adapters.exceptions import MCPValidationError, MissingSecretError
from app.core.config import Settings

_ENV_VAR_RE = re.compile(r"^[A-Z][A-Z0-9_]{1,127}$")
_FORBIDDEN_HEADERS = frozenset(
    {
        "host",
        "content-length",
        "connection",
        "transfer-encoding",
        "upgrade",
        "te",
        "trailer",
        "proxy-authorization",
        "proxy-connection",
    }
)
_VALID_AUTH_TYPES = frozenset({"none", "bearer", "api_key", "custom_headers"})
_VALID_SECRET_MODES = frozenset({"none", "encrypted_db", "env_ref"})


@dataclass(frozen=True)
class ParsedKeyEntry:
    """Versioned Fernet key entry."""

    version: str
    fernet: Fernet


def _parse_key_spec(raw: str, default_version: str = "v1") -> ParsedKeyEntry:
    raw = raw.strip()
    if ":" in raw:
        version, key_str = raw.split(":", 1)
        version = version.strip()
        key_str = key_str.strip()
    else:
        version = default_version
        key_str = raw
    if not version or not key_str:
        raise MissingSecretError("Invalid MCP encryption key format.")
    try:
        fernet = Fernet(key_str.encode("utf-8"))
    except Exception as exc:
        raise MissingSecretError("Invalid MCP Fernet encryption key.") from exc
    return ParsedKeyEntry(version=version, fernet=fernet)


class CredentialVault:
    """Encrypts/decrypts DB credentials with MultiFernet and resolves env_ref secrets."""

    def __init__(self, settings: Settings) -> None:
        self._primary: ParsedKeyEntry | None = None
        self._multi: MultiFernet | None = None
        self._load_keys(settings)

    def _load_keys(self, settings: Settings) -> None:
        entries: list[ParsedKeyEntry] = []
        if settings.mcp_credentials_encryption_key:
            self._primary = _parse_key_spec(
                settings.mcp_credentials_encryption_key, default_version="v1"
            )
            entries.append(self._primary)
        if settings.mcp_credentials_previous_keys:
            for idx, item in enumerate(settings.mcp_credentials_previous_keys.split(",")):
                cleaned = item.strip()
                if cleaned:
                    entries.append(_parse_key_spec(cleaned, default_version=f"prev_{idx}"))
        if entries:
            self._multi = MultiFernet([e.fernet for e in entries])

    @property
    def active_key_version(self) -> str | None:
        return self._primary.version if self._primary else None

    def validate_and_seal(
        self,
        *,
        auth_type: str,
        secret_mode: str,
        secret_value: str | None = None,
        env_var_name: str | None = None,
        header_name: str | None = None,
        allow_encrypted_db: bool = True,
    ) -> dict[str, Any]:
        """Validate auth_type/secret_mode matrix and return sealed auth_config_json."""
        if auth_type not in _VALID_AUTH_TYPES:
            raise MCPValidationError(f"Unsupported auth_type '{auth_type}'.")
        if secret_mode not in _VALID_SECRET_MODES:
            raise MCPValidationError(f"Unsupported secret_mode '{secret_mode}'.")

        if auth_type == "none":
            if secret_mode != "none" or secret_value or env_var_name:
                raise MCPValidationError(
                    "auth_type 'none' requires secret_mode 'none' without secret or env_var_name."
                )
            return {
                "auth_type": "none",
                "secret_mode": "none",
                "key_version": None,
                "ciphertext": None,
                "env_var_name": None,
                "header_name": None,
                "has_secret": False,
            }

        if secret_mode == "none":
            raise MCPValidationError(
                f"auth_type '{auth_type}' requires secret_mode 'encrypted_db' or 'env_ref'."
            )

        resolved_header = header_name.strip() if header_name else None
        if auth_type == "bearer":
            resolved_header = resolved_header or "Authorization"
        elif auth_type in ("api_key", "custom_headers") and not resolved_header:
            raise MCPValidationError(
                f"auth_type '{auth_type}' requires a non-empty header_name."
            )
        if resolved_header and resolved_header.lower() in _FORBIDDEN_HEADERS:
            raise MCPValidationError(f"Header '{resolved_header}' is forbidden for MCP auth.")

        if secret_mode == "encrypted_db":
            if not allow_encrypted_db:
                raise MCPValidationError(
                    "Declarative config files must use 'env_ref' or 'none', not 'encrypted_db'."
                )
            if not secret_value:
                raise MCPValidationError(
                    "secret_mode 'encrypted_db' requires a non-empty secret_value."
                )
            if env_var_name:
                raise MCPValidationError(
                    "env_var_name must not be set when secret_mode is 'encrypted_db'."
                )
            if self._primary is None:
                raise MissingSecretError(
                    "MCP_CREDENTIALS_ENCRYPTION_KEY is not configured for encrypting secrets."
                )
            token = self._primary.fernet.encrypt(secret_value.encode("utf-8")).decode("utf-8")
            return {
                "auth_type": auth_type,
                "secret_mode": "encrypted_db",
                "key_version": self._primary.version,
                "ciphertext": token,
                "env_var_name": None,
                "header_name": resolved_header,
                "has_secret": True,
            }

        # secret_mode == "env_ref"
        if secret_value:
            raise MCPValidationError(
                "secret_value must not be provided when secret_mode is 'env_ref'."
            )
        if not env_var_name or not _ENV_VAR_RE.match(env_var_name):
            raise MCPValidationError(
                "secret_mode 'env_ref' requires an uppercase env_var_name (e.g., MCP_ERP_TOKEN)."
            )
        return {
            "auth_type": auth_type,
            "secret_mode": "env_ref",
            "key_version": None,
            "ciphertext": None,
            "env_var_name": env_var_name,
            "header_name": resolved_header,
            "has_secret": True,
        }

    def resolve_headers(self, auth_config: dict[str, Any]) -> dict[str, str]:
        """Resolve runtime HTTP auth headers from sealed auth_config_json."""
        auth_type = auth_config.get("auth_type", "none")
        secret_mode = auth_config.get("secret_mode", "none")
        if auth_type == "none" or secret_mode == "none":
            return {}

        secret: str
        if secret_mode == "encrypted_db":
            ciphertext = auth_config.get("ciphertext")
            if not ciphertext or self._multi is None:
                raise MissingSecretError()
            try:
                secret = self._multi.decrypt(str(ciphertext).encode("utf-8")).decode("utf-8")
            except InvalidToken as exc:
                raise MissingSecretError(
                    "Unable to decrypt MCP server credentials with configured keys."
                ) from exc
        elif secret_mode == "env_ref":
            env_name = str(auth_config.get("env_var_name") or "")
            if not env_name:
                raise MissingSecretError()
            val = os.getenv(env_name)
            if not val:
                raise MissingSecretError(
                    "Referenced environment secret for MCP server is missing or empty."
                )
            secret = val
        else:
            raise MissingSecretError()

        header_name = str(auth_config.get("header_name") or "Authorization")
        if auth_type == "bearer":
            return {header_name: f"Bearer {secret}"}
        return {header_name: secret}

    def rotate_auth_config(self, auth_config: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        """Re-encrypt encrypted_db payload with active primary key if key_version differs."""
        if auth_config.get("secret_mode") != "encrypted_db":
            return auth_config, False
        if self._primary is None or self._multi is None:
            raise MissingSecretError(
                "MCP_CREDENTIALS_ENCRYPTION_KEY is required for credential rotation."
            )
        if auth_config.get("key_version") == self._primary.version:
            return auth_config, False
        ciphertext = auth_config.get("ciphertext")
        if not ciphertext:
            raise MissingSecretError()
        try:
            rotated = self._multi.rotate(str(ciphertext).encode("utf-8")).decode("utf-8")
        except InvalidToken as exc:
            raise MissingSecretError(
                "Failed to rotate MCP server credentials with configured keys."
            ) from exc
        updated = dict(auth_config)
        updated["ciphertext"] = rotated
        updated["key_version"] = self._primary.version
        return updated, True

    @staticmethod
    def redact(auth_config: dict[str, Any]) -> dict[str, Any]:
        """Return safe redacted summary for API responses and audit logs."""
        return {
            "auth_type": auth_config.get("auth_type", "none"),
            "secret_mode": auth_config.get("secret_mode", "none"),
            "key_version": auth_config.get("key_version"),
            "env_var_name": auth_config.get("env_var_name"),
            "header_name": auth_config.get("header_name"),
            "has_secret": bool(auth_config.get("has_secret", False)),
        }

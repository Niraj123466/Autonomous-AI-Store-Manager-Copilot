"""Centralized secret and PII redaction utilities for logs, traces, and Langfuse."""

import hashlib
import re
from typing import Any

_SENSITIVE_KEY_FRAGMENTS = (
    "password",
    "passwd",
    "secret",
    "token",
    "authorization",
    "auth_header",
    "cookie",
    "set-cookie",
    "dsn",
    "database_url",
    "connection_string",
    "api_key",
    "apikey",
    "bearer",
    "credential",
    "ciphertext",
    "encryption_key",
    "private_key",
    "signing_key",
    "jwt",
    "session_id",
    "header",
    "x-api-key",
)

_SENSITIVE_VALUE_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    # Bearer tokens
    (re.compile(r"(?i)\bBearer\s+[A-Za-z0-9\-._~+/]+=*"), "Bearer [REDACTED]"),
    # JWTs (three base64url segments)
    (
        re.compile(r"\beyJ[A-Za-z0-9\-_]+\.[A-Za-z0-9\-_]+\.[A-Za-z0-9\-_]+\b"),
        "[REDACTED_JWT]",
    ),
    # PostgreSQL / generic DSNs with credentials
    (
        re.compile(r"(?i)\b(postgres(?:ql)?(?:\+\w+)?://)([^:@\s]+):([^@\s]+)@"),
        r"\1[REDACTED]:[REDACTED]@",
    ),
    # Common API key prefixes (Google, OpenAI, Langfuse, AWS)
    (re.compile(r"\bAIza[0-9A-Za-z\-_]{20,}\b"), "[REDACTED_API_KEY]"),
    (re.compile(r"\b(?:sk|pk)-lf-[A-Za-z0-9\-_]{10,}\b"), "[REDACTED_LANGFUSE_KEY]"),
    (re.compile(r"\bsk-[A-Za-z0-9\-_]{20,}\b"), "[REDACTED_API_KEY]"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[REDACTED_AWS_KEY]"),
    # Emails in telemetry payloads
    (
        re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b"),
        "[REDACTED_EMAIL]",
    ),
)


def is_sensitive_key(key: str) -> bool:
    """Return True if a dict key name likely holds sensitive data."""
    lowered = key.lower().strip()
    return any(fragment in lowered for fragment in _SENSITIVE_KEY_FRAGMENTS)


def redact_string(value: str, *, max_length: int = 2000) -> str:
    """Redact common secret patterns and truncate excessively long strings."""
    sanitized = value
    for pattern, replacement in _SENSITIVE_VALUE_PATTERNS:
        sanitized = pattern.sub(replacement, sanitized)
    if len(sanitized) > max_length:
        return sanitized[:max_length] + "...[TRUNCATED]"
    return sanitized


def redact_data(
    value: Any,
    *,
    max_depth: int = 6,
    max_string_length: int = 2000,
    max_items: int = 50,
    _depth: int = 0,
) -> Any:
    """Recursively redact sensitive keys and string patterns without raising."""
    if _depth >= max_depth:
        return "[TRUNCATED_DEPTH]"
    if value is None or isinstance(value, bool | int | float):
        return value
    if isinstance(value, str):
        return redact_string(value, max_length=max_string_length)
    if isinstance(value, dict):
        result: dict[str, Any] = {}
        for idx, (key, item) in enumerate(value.items()):
            if idx >= max_items:
                result["_truncated_keys"] = len(value) - max_items
                break
            key_str = str(key)
            if is_sensitive_key(key_str):
                result[key_str] = "[REDACTED]"
            else:
                result[key_str] = redact_data(
                    item,
                    max_depth=max_depth,
                    max_string_length=max_string_length,
                    max_items=max_items,
                    _depth=_depth + 1,
                )
        return result
    if isinstance(value, list | tuple):
        items = [
            redact_data(
                item,
                max_depth=max_depth,
                max_string_length=max_string_length,
                max_items=max_items,
                _depth=_depth + 1,
            )
            for item in value[:max_items]
        ]
        if len(value) > max_items:
            items.append(f"[{len(value) - max_items} MORE ITEMS TRUNCATED]")
        return items
    return redact_string(str(value), max_length=max_string_length)


def summarize_payload(value: Any) -> dict[str, Any]:
    """Return a privacy-preserving structural summary instead of raw AI/tool content."""
    if value is None:
        return {"present": False}
    if isinstance(value, str):
        digest = hashlib.sha256(value.encode("utf-8", errors="ignore")).hexdigest()[:12]
        return {"type": "str", "char_count": len(value), "sha256_prefix": digest}
    if isinstance(value, dict):
        return {
            "type": "dict",
            "key_count": len(value),
            "keys": sorted(str(k) for k in list(value.keys())[:20]),
        }
    if isinstance(value, list | tuple):
        return {"type": "list", "item_count": len(value)}
    return {"type": type(value).__name__}


def mask_ai_payload(value: Any, *, capture_content: bool = False) -> Any:
    """Apply masking policy before exporting AI prompts, responses, or tool payloads."""
    if not capture_content:
        return summarize_payload(value)
    return redact_data(value, max_string_length=1000)


def langfuse_mask(*, data: Any, **_kwargs: Any) -> Any:
    """Langfuse SDK `mask` callback applying defense-in-depth redaction."""
    return redact_data(data, max_string_length=1000)

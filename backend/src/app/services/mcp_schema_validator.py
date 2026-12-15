"""Validation, sanitization, schema hashing, and untrusted hint extraction for MCP tools."""

import hashlib
import json
import re
from dataclasses import dataclass
from typing import Any

from jsonschema import Draft7Validator, Draft202012Validator
from jsonschema.exceptions import SchemaError

_TOOL_NAME_RE = re.compile(r"^[a-zA-Z0-9_.:-]{1,128}$")
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
MAX_DESCRIPTION_LEN = 4000
MAX_SCHEMA_BYTES = 65_536
MAX_SCHEMA_DEPTH = 16


@dataclass(frozen=True)
class ValidatedToolResult:
    """Normalized validation result for a discovered MCP tool."""

    name: str
    description: str | None
    input_schema: dict[str, Any]
    output_schema: dict[str, Any] | None
    schema_hash: str
    discovered_classification: str
    validation_status: str
    validation_error: str | None


def sanitize_untrusted_text(value: str | None, max_len: int = MAX_DESCRIPTION_LEN) -> str | None:
    """Strip control characters and bound length for untrusted external MCP text."""
    if value is None:
        return None
    cleaned = _CONTROL_CHARS_RE.sub("", value).strip()
    if len(cleaned) > max_len:
        return cleaned[:max_len]
    return cleaned


def _json_depth(obj: Any, current: int = 0) -> int:
    if current > MAX_SCHEMA_DEPTH:
        return current
    if isinstance(obj, dict):
        if not obj:
            return current + 1
        return max(_json_depth(v, current + 1) for v in obj.values())
    if isinstance(obj, list):
        if not obj:
            return current + 1
        return max(_json_depth(v, current + 1) for v in obj)
    return current


def _validate_json_schema(schema: Any, label: str) -> str | None:
    if not isinstance(schema, dict):
        return f"{label} must be a JSON object."
    try:
        serialized = json.dumps(schema, sort_keys=True, separators=(",", ":"))
    except (TypeError, ValueError):
        return f"{label} is not JSON-serializable."
    if len(serialized.encode("utf-8")) > MAX_SCHEMA_BYTES:
        return f"{label} exceeds maximum size of {MAX_SCHEMA_BYTES} bytes."
    if _json_depth(schema) > MAX_SCHEMA_DEPTH:
        return f"{label} exceeds maximum nesting depth of {MAX_SCHEMA_DEPTH}."
    try:
        Draft202012Validator.check_schema(schema)
    except SchemaError:
        try:
            Draft7Validator.check_schema(schema)
        except SchemaError as exc:
            return f"{label} is invalid JSON Schema: {exc.message[:200]}"
    return None


def compute_schema_hash(
    input_schema: dict[str, Any],
    output_schema: dict[str, Any] | None = None,
) -> str:
    """Compute deterministic SHA-256 hash of canonical input and output schemas."""
    payload = {"input_schema": input_schema, "output_schema": output_schema}
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def extract_discovered_classification(annotations: Any) -> str:
    """Extract untrusted read/write hint; defaults conservatively to 'write'."""
    if not isinstance(annotations, dict):
        return "write"
    read_only = annotations.get("readOnlyHint")
    destructive = annotations.get("destructiveHint")
    if read_only is True and destructive is not True:
        return "read_only"
    return "write"


class MCPSchemaValidator:
    """Validates discovered MCP tools without trusting external metadata."""

    def validate_tool(self, raw_tool: dict[str, Any]) -> ValidatedToolResult:
        raw_name = str(raw_tool.get("name") or "").strip()
        if not _TOOL_NAME_RE.match(raw_name):
            return ValidatedToolResult(
                name=raw_name[:128] or "<unnamed>",
                description=sanitize_untrusted_text(
                    raw_tool.get("description")
                    if isinstance(raw_tool.get("description"), str)
                    else None
                ),
                input_schema={},
                output_schema=None,
                schema_hash=compute_schema_hash({}, None),
                discovered_classification="write",
                validation_status="invalid_schema",
                validation_error="Tool name is missing or violates allowed identifier pattern.",
            )

        desc = sanitize_untrusted_text(
            raw_tool.get("description") if isinstance(raw_tool.get("description"), str) else None
        )
        raw_input_schema = raw_tool.get("inputSchema")
        raw_output_schema = raw_tool.get("outputSchema")
        discovered_cls = extract_discovered_classification(raw_tool.get("annotations"))

        err = _validate_json_schema(raw_input_schema, "inputSchema")
        if err is None and raw_output_schema is not None:
            err = _validate_json_schema(raw_output_schema, "outputSchema")

        if err is not None:
            return ValidatedToolResult(
                name=raw_name,
                description=desc,
                input_schema={},
                output_schema=None,
                schema_hash=compute_schema_hash({}, None),
                discovered_classification=discovered_cls,
                validation_status="invalid_schema",
                validation_error=err[:512],
            )

        input_schema: dict[str, Any] = dict(raw_input_schema)  # type: ignore[arg-type]
        output_schema: dict[str, Any] | None = (
            dict(raw_output_schema) if isinstance(raw_output_schema, dict) else None
        )
        return ValidatedToolResult(
            name=raw_name,
            description=desc,
            input_schema=input_schema,
            output_schema=output_schema,
            schema_hash=compute_schema_hash(input_schema, output_schema),
            discovered_classification=discovered_cls,
            validation_status="valid",
            validation_error=None,
        )


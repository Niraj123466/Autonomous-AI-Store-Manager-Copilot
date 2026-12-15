"""Unit tests for MCPSchemaValidator, bounds, hashing, and untrusted hints."""

from app.services.mcp_schema_validator import MCPSchemaValidator


def test_valid_tool_and_untrusted_hint_extraction() -> None:
    validator = MCPSchemaValidator()
    res = validator.validate_tool(
        {
            "name": "erp.get_stock",
            "description": "Fetch\x00 stock\x07 levels",
            "inputSchema": {"type": "object", "properties": {"sku": {"type": "string"}}},
            "annotations": {"readOnlyHint": True},
        }
    )
    assert res.validation_status == "valid"
    assert res.discovered_classification == "read_only"
    assert res.description == "Fetch stock levels"
    assert len(res.schema_hash) == 64


def test_invalid_schema_and_destructive_hint() -> None:
    validator = MCPSchemaValidator()
    bad = validator.validate_tool(
        {
            "name": "bad_tool",
            "inputSchema": {"type": "not-a-json-schema-type"},
            "annotations": {"readOnlyHint": True, "destructiveHint": True},
        }
    )
    assert bad.validation_status == "invalid_schema"
    assert bad.discovered_classification == "write"
    assert bad.validation_error is not None


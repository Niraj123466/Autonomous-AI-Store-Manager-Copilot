"""Unit tests for StreamableHttpMCPTransport.call_tool (T014, T016)."""

import json

import httpx
import pytest

from app.adapters.exceptions import MCPConnectionError
from app.adapters.mcp.base import MCPConnectionParams
from app.adapters.mcp.streamable_http import MAX_TOOL_OUTPUT_CHARS, StreamableHttpMCPTransport


def test_call_tool_json_and_truncation() -> None:
    """Verify 2026-07-28 tools/call parses text/structuredContent and caps output length."""
    long_text = "x" * (MAX_TOOL_OUTPUT_CHARS + 500)

    def _handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("MCP-Protocol-Version") == "2026-07-28"
        body = json.loads(request.content.decode())
        assert body["method"] == "tools/call"
        assert body["params"]["name"] == "get_weather"
        return httpx.Response(
            200,
            json={
                "jsonrpc": "2.0",
                "id": body["id"],
                "result": {
                    "content": [{"type": "text", "text": long_text}],
                    "structuredContent": {"temp_c": 18},
                    "isError": False,
                },
            },
        )

    transport = StreamableHttpMCPTransport(http_transport=httpx.MockTransport(_handler))
    res = transport.call_tool(
        MCPConnectionParams(endpoint_url="https://mcp.example.com/mcp"),
        tool_name="get_weather",
        arguments={"city": "London"},
        allow_retries=True,
    )
    assert len(res.text_output) == MAX_TOOL_OUTPUT_CHARS
    assert res.raw_truncated is True
    assert res.structured_content == {"temp_c": 18}
    assert res.is_error is False


def test_call_tool_write_does_not_retry_on_timeout_or_503() -> None:
    """Verify allow_retries=False performs 0 automatic retries on ambiguous write failures."""
    calls = 0

    def _handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        raise httpx.ReadTimeout("ambiguous timeout")

    transport = StreamableHttpMCPTransport(http_transport=httpx.MockTransport(_handler))
    with pytest.raises(MCPConnectionError):
        transport.call_tool(
            MCPConnectionParams(endpoint_url="https://mcp.example.com/mcp", max_retries=3),
            tool_name="create_external_ticket",
            arguments={"title": "Test"},
            allow_retries=False,
        )
    assert calls == 1


def test_call_tool_read_retries_on_transient_503() -> None:
    """Verify allow_retries=True retries transient 503 for read-only calls."""
    calls = 0

    def _handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(503, text="busy")
        body = json.loads(request.content.decode())
        return httpx.Response(
            200,
            json={
                "jsonrpc": "2.0",
                "id": body["id"],
                "result": {"content": [{"type": "text", "text": "ok"}], "isError": False},
            },
        )

    transport = StreamableHttpMCPTransport(http_transport=httpx.MockTransport(_handler))
    res = transport.call_tool(
        MCPConnectionParams(endpoint_url="https://mcp.example.com/mcp", max_retries=2),
        tool_name="read_catalog",
        arguments={},
        allow_retries=True,
    )
    assert calls == 2
    assert res.text_output == "ok"


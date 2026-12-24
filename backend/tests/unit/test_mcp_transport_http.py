"""Unit tests for stateless StreamableHttpMCPTransport (MCP 2026-07-28)."""

import json

import httpx
import pytest

from app.adapters.exceptions import MCPConnectionError
from app.adapters.mcp.base import MCPConnectionParams
from app.adapters.mcp.streamable_http import MCP_PROTOCOL_VERSION, StreamableHttpMCPTransport


def test_stateless_initialize_headers_meta_and_sse_pagination() -> None:
    seen_methods: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        method = body["method"]
        seen_methods.append(method)
        req_id = body["id"]

        assert request.headers["MCP-Protocol-Version"] == MCP_PROTOCOL_VERSION
        assert request.headers["Mcp-Method"] == method
        assert body["params"]["_meta"]["protocolVersion"] == MCP_PROTOCOL_VERSION

        if method == "initialize":
            return httpx.Response(
                200,
                json={
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "protocolVersion": MCP_PROTOCOL_VERSION,
                        "serverInfo": {"name": "mock-erp", "version": "1.0.0"},
                        "capabilities": {"tools": {}},
                    },
                },
            )
        if method == "tools/list":
            cursor = body["params"].get("cursor")
            if cursor is None:
                tool_payload = {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "tools": [{"name": "get_sku", "inputSchema": {"type": "object"}}],
                        "nextCursor": "page-2",
                    },
                }
                sse_payload = f"event: message\ndata: {json.dumps(tool_payload)}\n\n"
                return httpx.Response(
                    200,
                    content=sse_payload.encode("utf-8"),
                    headers={"content-type": "text/event-stream"},
                )
            assert cursor == "page-2"
            return httpx.Response(
                200,
                json={
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "tools": [{"name": "list_orders", "inputSchema": {"type": "object"}}],
                    },
                },
            )
        return httpx.Response(404)

    transport = StreamableHttpMCPTransport(http_transport=httpx.MockTransport(handler))
    params = MCPConnectionParams(endpoint_url="https://mock.mcp.local/mcp")

    caps = transport.validate_connection(params)
    assert caps.protocol_version == MCP_PROTOCOL_VERSION
    assert caps.server_info["name"] == "mock-erp"

    tools = transport.list_tools(params)
    assert [t["name"] for t in tools] == ["get_sku", "list_orders"]
    assert seen_methods == ["initialize", "tools/list", "tools/list"]


def test_rejects_protocol_version_mismatch_and_id_mismatch() -> None:
    def version_mismatch_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "jsonrpc": "2.0",
                "id": body["id"],
                "result": {"protocolVersion": "2024-11-05", "capabilities": {}},
            },
        )

    t_ver = StreamableHttpMCPTransport(http_transport=httpx.MockTransport(version_mismatch_handler))
    with pytest.raises(MCPConnectionError, match="protocolVersion"):
        t_ver.validate_connection(MCPConnectionParams(endpoint_url="https://mock.mcp.local/mcp"))

    def id_mismatch_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "jsonrpc": "2.0",
                "id": "wrong-id",
                "result": {"protocolVersion": MCP_PROTOCOL_VERSION, "capabilities": {}},
            },
        )

    t_id = StreamableHttpMCPTransport(http_transport=httpx.MockTransport(id_mismatch_handler))
    with pytest.raises(MCPConnectionError, match="mismatched JSON-RPC"):
        t_id.validate_connection(MCPConnectionParams(endpoint_url="https://mock.mcp.local/mcp"))


def test_legacy_streamable_http_handshake_fallback_with_session_id() -> None:
    """Falls back cleanly to 2025-03-26 + Mcp-Session-Id when stateless 2026-07-28 gets 400."""
    seen: list[tuple[str, str | None, str | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        method = body["method"]
        proto = request.headers.get("mcp-protocol-version")
        sess = request.headers.get("mcp-session-id")
        seen.append((method, proto, sess))

        # Reject stateless 2026-07-28 calls with HTTP 400 like 2025-x servers do
        if proto == MCP_PROTOCOL_VERSION:
            return httpx.Response(400, json={"error": "Unsupported protocol version"})
        if method == "initialize":
            return httpx.Response(
                200,
                headers={"Mcp-Session-Id": "sess-123"},
                json={
                    "jsonrpc": "2.0",
                    "id": body["id"],
                    "result": {
                        "protocolVersion": "2025-03-26",
                        "serverInfo": {"name": "legacy-mcp", "version": "1.0.0"},
                        "capabilities": {"tools": {}},
                    },
                },
            )
        if method == "notifications/initialized":
            assert sess == "sess-123"
            return httpx.Response(202)
        if method == "tools/list":
            assert sess == "sess-123"
            return httpx.Response(
                200,
                json={
                    "jsonrpc": "2.0",
                    "id": body["id"],
                    "result": {
                        "tools": [{"name": "read_docs", "inputSchema": {"type": "object"}}]
                    },
                },
            )
        return httpx.Response(404)

    transport = StreamableHttpMCPTransport(http_transport=httpx.MockTransport(handler))
    params = MCPConnectionParams(endpoint_url="https://legacy.mcp.local/mcp")

    caps = transport.validate_connection(params)
    assert caps.protocol_version == "2025-03-26"
    assert caps.server_info["name"] == "legacy-mcp"

    tools = transport.list_tools(params)
    assert [t["name"] for t in tools] == ["read_docs"]
    assert ("notifications/initialized", "2025-03-26", "sess-123") in seen


def test_rejects_repeated_cursor_and_structured_jsonrpc_error() -> None:
    def looping_cursor_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "jsonrpc": "2.0",
                "id": body["id"],
                "result": {"tools": [], "nextCursor": "stuck-cursor"},
            },
        )

    t_loop = StreamableHttpMCPTransport(http_transport=httpx.MockTransport(looping_cursor_handler))
    with pytest.raises(MCPConnectionError, match="repeated"):
        t_loop.list_tools(MCPConnectionParams(endpoint_url="https://mock.mcp.local/mcp"))

    def rpc_error_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "jsonrpc": "2.0",
                "id": body["id"],
                "error": {"code": -32601, "message": "Method not found"},
            },
        )

    t_err = StreamableHttpMCPTransport(http_transport=httpx.MockTransport(rpc_error_handler))
    with pytest.raises(MCPConnectionError, match="-32601"):
        t_err.validate_connection(MCPConnectionParams(endpoint_url="https://mock.mcp.local/mcp"))


def test_pinned_ips_preserves_host_and_sni() -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["host"] = request.headers.get("host")
        captured["sni"] = request.extensions.get("sni_hostname")
        body = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "jsonrpc": "2.0",
                "id": body["id"],
                "result": {"protocolVersion": MCP_PROTOCOL_VERSION, "capabilities": {}},
            },
        )

    transport = StreamableHttpMCPTransport(http_transport=httpx.MockTransport(handler))
    transport.validate_connection(
        MCPConnectionParams(
            endpoint_url="https://erp.example.com:8443/mcp",
            pinned_ips=("93.184.216.34",),
        )
    )
    assert captured["url"] == "https://93.184.216.34:8443/mcp"
    assert captured["host"] == "erp.example.com:8443"
    assert captured["sni"] == "erp.example.com"


def test_rejects_redirects_and_auth_failures() -> None:
    def redirect_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "http://169.254.169.254/"})

    transport = StreamableHttpMCPTransport(http_transport=httpx.MockTransport(redirect_handler))
    with pytest.raises(MCPConnectionError, match="redirect"):
        transport.validate_connection(MCPConnectionParams(endpoint_url="https://mock.mcp.local/mcp"))

    def auth_fail_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": "unauthorized"})

    transport_auth = StreamableHttpMCPTransport(
        http_transport=httpx.MockTransport(auth_fail_handler)
    )
    with pytest.raises(MCPConnectionError, match="401") as exc_info:
        transport_auth.validate_connection(
            MCPConnectionParams(endpoint_url="https://mock.mcp.local/mcp")
        )
    assert exc_info.value.health_status == "degraded"

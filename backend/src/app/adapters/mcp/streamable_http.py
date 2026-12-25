"""Stateless Streamable HTTP MCP transport targeting MCP specification 2026-07-28."""

import json
import uuid
from typing import Any
from urllib.parse import urlparse, urlunparse

import httpx

from app.adapters.exceptions import MCPConnectionError
from app.adapters.mcp.base import (
    MCPConnectionParams,
    MCPServerCapabilities,
    MCPToolCallResult,
    MCPTransport,
)
from app.observability.langfuse_client import observe_operation

MCP_PROTOCOL_VERSION = "2026-07-28"
SUPPORTED_PROTOCOL_VERSIONS = frozenset(
    {
        MCP_PROTOCOL_VERSION,
        "2025-11-25",
        "2025-06-18",
        "2025-03-26",
    }
)
LEGACY_STREAMABLE_PROTOCOL_VERSION = "2025-03-26"
MAX_RESPONSE_BYTES = 2 * 1024 * 1024  # 2 MiB
MAX_DISCOVERY_PAGES = 20
MAX_DISCOVERED_TOOLS = 500
MAX_TOOL_OUTPUT_CHARS = 32_768
_TRANSIENT_STATUS_CODES = frozenset({502, 503, 504})


def _parse_sse_jsonrpc(body_text: str, request_id: str) -> dict[str, Any]:
    """Extract the matching JSON-RPC 2.0 response frame from an SSE text/event-stream body."""
    data_lines: list[str] = []
    frames: list[dict[str, Any]] = []

    def _flush() -> None:
        if not data_lines:
            return
        raw = "\n".join(data_lines).strip()
        data_lines.clear()
        if not raw:
            return
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise MCPConnectionError(
                "MCP server returned malformed JSON inside SSE event.",
                health_status="degraded",
            ) from exc
        if isinstance(parsed, dict):
            frames.append(parsed)

    for line in body_text.splitlines():
        if line == "":
            _flush()
        elif line.startswith("data:"):
            data_lines.append(line[5:].lstrip())
    _flush()

    for frame in frames:
        if (
            frame.get("jsonrpc") == "2.0"
            and str(frame.get("id")) == request_id
            and ("result" in frame or "error" in frame)
        ):
            return frame

    raise MCPConnectionError(
        "MCP server SSE stream did not contain a matching JSON-RPC 2.0 response.",
        health_status="degraded",
    )


def _build_pinned_target(
    endpoint_url: str, pinned_ips: tuple[str, ...]
) -> tuple[str, str | None, str | None]:
    """Rewrite URL host to pinned IP while preserving Host header and TLS SNI hostname."""
    if not pinned_ips:
        return endpoint_url, None, None

    parsed = urlparse(endpoint_url)
    hostname = parsed.hostname
    pinned_ip = pinned_ips[0]
    if not hostname or hostname == pinned_ip:
        return endpoint_url, None, None

    ip_host = f"[{pinned_ip}]" if ":" in pinned_ip else pinned_ip
    new_netloc = f"{ip_host}:{parsed.port}" if parsed.port else ip_host
    pinned_url = urlunparse(parsed._replace(netloc=new_netloc))
    sni_hostname = hostname if parsed.scheme.lower() == "https" else None
    return pinned_url, parsed.netloc, sni_hostname


class StreamableHttpMCPTransport(MCPTransport):
    """Streamable HTTP client supporting stateless 2026-07-28 and 2025-x MCP servers."""

    def __init__(self, http_transport: httpx.BaseTransport | None = None) -> None:
        self._http_transport = http_transport

    def _post_jsonrpc_with_headers(
        self,
        params: MCPConnectionParams,
        method: str,
        rpc_params: dict[str, Any],
        *,
        protocol_version: str = MCP_PROTOCOL_VERSION,
        include_meta: bool = True,
        include_mcp_method_header: bool = True,
        session_id: str | None = None,
        allow_retries: bool = True,
    ) -> tuple[dict[str, Any], httpx.Headers]:
        req_id = str(uuid.uuid4())
        enriched_params = (
            {
                **rpc_params,
                "_meta": {
                    "protocolVersion": protocol_version,
                    "client": "autonomous-store-manager",
                },
            }
            if include_meta
            else dict(rpc_params)
        )
        payload = {
            "jsonrpc": "2.0",
            "id": req_id,
            "method": method,
            "params": enriched_params,
        }
        target_url, host_header, sni_hostname = _build_pinned_target(
            params.endpoint_url, params.pinned_ips
        )
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "MCP-Protocol-Version": protocol_version,
            **params.headers,
        }
        if include_mcp_method_header:
            headers["Mcp-Method"] = method
        if session_id:
            headers["Mcp-Session-Id"] = session_id
        if host_header and "host" not in {k.lower() for k in headers}:
            headers["Host"] = host_header

        extensions: dict[str, Any] = {}
        if sni_hostname:
            extensions["sni_hostname"] = sni_hostname

        timeout = httpx.Timeout(
            timeout=params.timeout_seconds,
            connect=params.connect_timeout_seconds,
        )

        last_exc: Exception | None = None
        attempts = (max(0, min(params.max_retries, 3)) + 1) if allow_retries else 1
        dest_host = urlparse(params.endpoint_url).hostname or "unknown"

        with observe_operation(
            "mcp.connector_call",
            as_type="tool",
            metadata={
                "mcp_method": method,
                "destination_host": dest_host,
                "protocol_version": protocol_version,
                "max_attempts": attempts,
            },
        ) as obs:
            for attempt in range(attempts):
                try:
                    with httpx.Client(
                        timeout=timeout,
                        follow_redirects=False,
                        transport=self._http_transport,
                    ) as client:
                        response = client.post(
                            target_url,
                            json=payload,
                            headers=headers,
                            extensions=extensions or None,
                        )
                except (httpx.TimeoutException, httpx.ConnectError, httpx.NetworkError) as exc:
                    last_exc = exc
                    if attempt + 1 < attempts:
                        continue
                    obs.update(
                        level="ERROR",
                        status_message=type(exc).__name__,
                        metadata={"attempt": attempt + 1, "outcome": "network_error"},
                    )
                    raise MCPConnectionError(
                        "Timed out or failed to connect to MCP server.",
                        health_status="unreachable",
                    ) from exc
                except httpx.HTTPError as exc:
                    obs.update(
                        level="ERROR",
                        status_message=type(exc).__name__,
                        metadata={"attempt": attempt + 1, "outcome": "http_client_error"},
                    )
                    raise MCPConnectionError(
                        "HTTP client error communicating with MCP server.",
                        health_status="unreachable",
                    ) from exc

                if 300 <= response.status_code < 400:
                    obs.update(
                        level="ERROR",
                        status_message="redirect_disallowed",
                        metadata={
                            "http_status": response.status_code,
                            "attempt": attempt + 1,
                        },
                    )
                    raise MCPConnectionError(
                        "MCP server attempted an HTTP redirect, which is disallowed.",
                        health_status="degraded",
                    )
                if response.status_code in (401, 403):
                    obs.update(
                        level="ERROR",
                        status_message="auth_rejected",
                        metadata={
                            "http_status": response.status_code,
                            "attempt": attempt + 1,
                        },
                    )
                    raise MCPConnectionError(
                        f"MCP server rejected authentication (HTTP {response.status_code}).",
                        health_status="degraded",
                    )
                if response.status_code in _TRANSIENT_STATUS_CODES and attempt + 1 < attempts:
                    continue
                if response.status_code >= 400:
                    obs.update(
                        level="ERROR",
                        status_message=f"http_{response.status_code}",
                        metadata={
                            "http_status": response.status_code,
                            "attempt": attempt + 1,
                        },
                    )
                    raise MCPConnectionError(
                        f"MCP server returned HTTP {response.status_code}.",
                        health_status="degraded",
                    )

                content_bytes = response.content
                if len(content_bytes) > MAX_RESPONSE_BYTES:
                    obs.update(
                        level="ERROR",
                        status_message="payload_too_large",
                        metadata={"http_status": response.status_code, "attempt": attempt + 1},
                    )
                    raise MCPConnectionError(
                        "MCP server response exceeded maximum allowed payload size.",
                        health_status="degraded",
                    )

                content_type = response.headers.get("content-type", "").lower()
                if "text/event-stream" in content_type:
                    text = content_bytes.decode("utf-8", errors="replace")
                    rpc_msg = _parse_sse_jsonrpc(text, req_id)
                else:
                    try:
                        parsed = json.loads(content_bytes.decode("utf-8"))
                    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                        raise MCPConnectionError(
                            "MCP server returned invalid JSON payload.",
                            health_status="degraded",
                        ) from exc
                    if not isinstance(parsed, dict):
                        raise MCPConnectionError(
                            "MCP server JSON-RPC response must be an object.",
                            health_status="degraded",
                        )
                    rpc_msg = parsed

                if rpc_msg.get("jsonrpc") != "2.0" or str(rpc_msg.get("id")) != req_id:
                    raise MCPConnectionError(
                        "MCP server returned mismatched JSON-RPC 2.0 version or response id.",
                        health_status="degraded",
                    )

                if "error" in rpc_msg:
                    err_obj = rpc_msg.get("error")
                    if (
                        not isinstance(err_obj, dict)
                        or not isinstance(err_obj.get("code"), int)
                        or not isinstance(err_obj.get("message"), str)
                    ):
                        raise MCPConnectionError(
                            "MCP server returned malformed JSON-RPC error object.",
                            health_status="degraded",
                        )
                    obs.update(
                        level="ERROR",
                        status_message=f"jsonrpc_error_{err_obj['code']}",
                        metadata={"http_status": response.status_code, "attempt": attempt + 1},
                    )
                    raise MCPConnectionError(
                        f"MCP server returned JSON-RPC error [{err_obj['code']}]: "
                        f"{err_obj['message'][:200]}",
                        health_status="degraded",
                    )

                result = rpc_msg.get("result")
                if not isinstance(result, dict):
                    raise MCPConnectionError(
                        "MCP server JSON-RPC response missing 'result' object.",
                        health_status="degraded",
                    )
                obs.update(
                    metadata={
                        "http_status": response.status_code,
                        "attempt": attempt + 1,
                        "outcome": "success",
                    }
                )
                return result, response.headers

            raise MCPConnectionError(
                f"MCP server connection failed after retries: {type(last_exc).__name__}",
                health_status="unreachable",
            )

    def _post_jsonrpc(
        self,
        params: MCPConnectionParams,
        method: str,
        rpc_params: dict[str, Any],
        *,
        allow_retries: bool = True,
    ) -> dict[str, Any]:
        result, _headers = self._post_jsonrpc_with_headers(
            params,
            method,
            rpc_params,
            allow_retries=allow_retries,
        )
        return result

    def _send_initialized_notification(
        self,
        params: MCPConnectionParams,
        *,
        protocol_version: str,
        session_id: str | None,
    ) -> None:
        """Best-effort notifications/initialized for stateful 2025-x MCP servers."""
        target_url, host_header, sni_hostname = _build_pinned_target(
            params.endpoint_url, params.pinned_ips
        )
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "MCP-Protocol-Version": protocol_version,
            **params.headers,
        }
        if session_id:
            headers["Mcp-Session-Id"] = session_id
        if host_header and "host" not in {k.lower() for k in headers}:
            headers["Host"] = host_header
        extensions: dict[str, Any] = {}
        if sni_hostname:
            extensions["sni_hostname"] = sni_hostname
        timeout = httpx.Timeout(
            timeout=params.timeout_seconds,
            connect=params.connect_timeout_seconds,
        )
        try:
            with httpx.Client(
                timeout=timeout,
                follow_redirects=False,
                transport=self._http_transport,
            ) as client:
                client.post(
                    target_url,
                    json={"jsonrpc": "2.0", "method": "notifications/initialized"},
                    headers=headers,
                    extensions=extensions or None,
                )
        except httpx.HTTPError:
            # Some stateless/hybrid servers ignore or reject notifications; proceed to RPC call.
            pass

    def _open_legacy_session(
        self, params: MCPConnectionParams
    ) -> tuple[MCPServerCapabilities, str | None]:
        """Initialize a 2025-x Streamable HTTP MCP session and return caps + session id."""
        result, resp_headers = self._post_jsonrpc_with_headers(
            params,
            method="initialize",
            rpc_params={
                "protocolVersion": LEGACY_STREAMABLE_PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "autonomous-store-manager", "version": "0.1.0"},
            },
            protocol_version=LEGACY_STREAMABLE_PROTOCOL_VERSION,
            include_meta=False,
            include_mcp_method_header=False,
        )
        protocol_version = str(result.get("protocolVersion") or "")
        if protocol_version not in SUPPORTED_PROTOCOL_VERSIONS:
            supported = ", ".join(sorted(SUPPORTED_PROTOCOL_VERSIONS))
            raise MCPConnectionError(
                f"MCP server protocolVersion '{protocol_version or 'missing'}' "
                f"does not match supported versions ({supported}).",
                health_status="degraded",
            )
        session_id = resp_headers.get("mcp-session-id")
        self._send_initialized_notification(
            params, protocol_version=protocol_version, session_id=session_id
        )
        server_info = result.get("serverInfo")
        capabilities = result.get("capabilities")
        return (
            MCPServerCapabilities(
                protocol_version=protocol_version,
                server_info=dict(server_info) if isinstance(server_info, dict) else {},
                capabilities=dict(capabilities) if isinstance(capabilities, dict) else {},
            ),
            session_id,
        )

    @staticmethod
    def _should_fallback_to_legacy(exc: MCPConnectionError) -> bool:
        msg = str(exc)
        return (
            "HTTP 400" in msg
            or "HTTP 406" in msg
            or "session" in msg.lower()
            or "not initialized" in msg.lower()
        )

    def validate_connection(self, params: MCPConnectionParams) -> MCPServerCapabilities:
        """Initialize check: tries stateless 2026-07-28 first, then 2025-x Streamable HTTP."""
        try:
            result = self._post_jsonrpc(
                params,
                method="initialize",
                rpc_params={
                    "protocolVersion": MCP_PROTOCOL_VERSION,
                    "capabilities": {},
                    "clientInfo": {"name": "autonomous-store-manager", "version": "0.1.0"},
                },
            )
        except MCPConnectionError as exc:
            if self._should_fallback_to_legacy(exc):
                caps, _session_id = self._open_legacy_session(params)
                return caps
            raise

        protocol_version = str(result.get("protocolVersion") or "")
        if protocol_version not in SUPPORTED_PROTOCOL_VERSIONS:
            raise MCPConnectionError(
                f"MCP server protocolVersion '{protocol_version or 'missing'}' "
                f"does not match required '{MCP_PROTOCOL_VERSION}'.",
                health_status="degraded",
            )
        server_info = result.get("serverInfo")
        capabilities = result.get("capabilities")
        return MCPServerCapabilities(
            protocol_version=protocol_version,
            server_info=dict(server_info) if isinstance(server_info, dict) else {},
            capabilities=dict(capabilities) if isinstance(capabilities, dict) else {},
        )

    def list_tools(self, params: MCPConnectionParams) -> list[dict[str, Any]]:
        """Paginated tools/list supporting stateless 2026-07-28 and 2025-x sessions."""
        try:
            return self._list_tools_impl(params)
        except MCPConnectionError as exc:
            if not self._should_fallback_to_legacy(exc):
                raise
            caps, session_id = self._open_legacy_session(params)
            return self._list_tools_impl(
                params,
                protocol_version=caps.protocol_version,
                include_meta=False,
                include_mcp_method_header=False,
                session_id=session_id,
            )

    def _list_tools_impl(
        self,
        params: MCPConnectionParams,
        *,
        protocol_version: str = MCP_PROTOCOL_VERSION,
        include_meta: bool = True,
        include_mcp_method_header: bool = True,
        session_id: str | None = None,
    ) -> list[dict[str, Any]]:
        collected: list[dict[str, Any]] = []
        cursor: str | None = None
        seen_cursors: set[str] = set()

        for _page in range(MAX_DISCOVERY_PAGES):
            rpc_params: dict[str, Any] = {}
            if cursor is not None:
                rpc_params["cursor"] = cursor
            result, _headers = self._post_jsonrpc_with_headers(
                params,
                method="tools/list",
                rpc_params=rpc_params,
                protocol_version=protocol_version,
                include_meta=include_meta,
                include_mcp_method_header=include_mcp_method_header,
                session_id=session_id,
            )
            tools = result.get("tools")
            if not isinstance(tools, list):
                raise MCPConnectionError(
                    "MCP tools/list response missing 'tools' array.",
                    health_status="degraded",
                )
            for item in tools:
                if isinstance(item, dict):
                    collected.append(item)
                    if len(collected) >= MAX_DISCOVERED_TOOLS:
                        return collected
            next_cursor = result.get("nextCursor")
            if not next_cursor:
                break
            next_cursor_str = str(next_cursor)
            if next_cursor_str == cursor or next_cursor_str in seen_cursors:
                raise MCPConnectionError(
                    "MCP server returned a repeated tools/list pagination cursor.",
                    health_status="degraded",
                )
            seen_cursors.add(next_cursor_str)
            cursor = next_cursor_str

        return collected

    def call_tool(
        self,
        params: MCPConnectionParams,
        *,
        tool_name: str,
        arguments: dict[str, Any],
        allow_retries: bool = True,
    ) -> MCPToolCallResult:
        """Invoke an MCP tool over Streamable HTTP (2026-07-28 or 2025-x fallback)."""
        try:
            result = self._post_jsonrpc(
                params,
                method="tools/call",
                rpc_params={"name": tool_name, "arguments": arguments},
                allow_retries=allow_retries,
            )
        except MCPConnectionError as exc:
            if not self._should_fallback_to_legacy(exc):
                raise
            caps, session_id = self._open_legacy_session(params)
            result, _headers = self._post_jsonrpc_with_headers(
                params,
                method="tools/call",
                rpc_params={"name": tool_name, "arguments": arguments},
                protocol_version=caps.protocol_version,
                include_meta=False,
                include_mcp_method_header=False,
                session_id=session_id,
                allow_retries=allow_retries,
            )
        raw_content = result.get("content")
        content_list: list[dict[str, Any]] = (
            [item for item in raw_content if isinstance(item, dict)]
            if isinstance(raw_content, list)
            else []
        )
        text_parts = [
            str(item.get("text"))
            for item in content_list
            if item.get("type") == "text" and item.get("text") is not None
        ]
        combined_text = "\n".join(text_parts)
        raw_truncated = False
        if len(combined_text) > MAX_TOOL_OUTPUT_CHARS:
            combined_text = combined_text[:MAX_TOOL_OUTPUT_CHARS]
            raw_truncated = True

        structured = result.get("structuredContent")
        return MCPToolCallResult(
            content=content_list,
            text_output=combined_text,
            is_error=bool(result.get("isError", False)),
            structured_content=dict(structured) if isinstance(structured, dict) else None,
            raw_truncated=raw_truncated,
        )

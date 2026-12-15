"""Extensible MCP transport abstraction (Streamable HTTP initially, STDIO-compatible)."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class MCPConnectionParams:
    """Transport-agnostic connection parameters for an MCP server."""

    endpoint_url: str
    headers: dict[str, str] = field(default_factory=dict)
    connect_timeout_seconds: float = 5.0
    timeout_seconds: float = 15.0
    max_retries: int = 2
    pinned_ips: tuple[str, ...] = ()


@dataclass(frozen=True)
class MCPServerCapabilities:
    """Sanitized capabilities returned by MCP initialize."""

    protocol_version: str
    server_info: dict[str, Any]
    capabilities: dict[str, Any]


@dataclass(frozen=True)
class MCPToolCallResult:
    """Governed result returned from MCP tools/call."""

    content: list[dict[str, Any]]
    text_output: str
    is_error: bool = False
    structured_content: dict[str, Any] | None = None
    raw_truncated: bool = False


class MCPTransport(ABC):
    """Abstract MCP transport interface."""

    @abstractmethod
    def validate_connection(self, params: MCPConnectionParams) -> MCPServerCapabilities:
        """Verify reachability, auth, and MCP protocol capabilities."""

    @abstractmethod
    def list_tools(self, params: MCPConnectionParams) -> list[dict[str, Any]]:
        """Discover raw tool definitions without executing any tool."""

    @abstractmethod
    def call_tool(
        self,
        params: MCPConnectionParams,
        *,
        tool_name: str,
        arguments: dict[str, Any],
        allow_retries: bool = True,
    ) -> MCPToolCallResult:
        """Invoke an approved, active MCP tool through the governed transport."""


"""MCP transport factory supporting Streamable HTTP and future STDIO."""

from app.adapters.exceptions import UnsupportedTransportError
from app.adapters.mcp.base import MCPTransport
from app.adapters.mcp.streamable_http import StreamableHttpMCPTransport


def get_mcp_transport(transport_type: str) -> MCPTransport:
    """Return an MCPTransport implementation for the requested transport_type."""
    if transport_type == "streamable_http":
        return StreamableHttpMCPTransport()
    if transport_type == "stdio":
        raise UnsupportedTransportError(
            "STDIO MCP transport is not enabled in this release; use 'streamable_http'."
        )
    raise UnsupportedTransportError(f"Unsupported MCP transport_type '{transport_type}'.")


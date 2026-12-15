"""SSRF and outbound URL validation for external MCP servers."""

import fnmatch
import ipaddress
import socket
from dataclasses import dataclass
from urllib.parse import urlparse

from app.adapters.exceptions import MCPValidationError
from app.core.config import Settings

IPAddr = ipaddress.IPv4Address | ipaddress.IPv6Address
IPNet = ipaddress.IPv4Network | ipaddress.IPv6Network

_METADATA_NETS: tuple[IPNet, ...] = (
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("fe80::/10"),
)


@dataclass(frozen=True)
class ValidatedEndpoint:
    """Validated URL and pinned destination IP(s) to prevent DNS rebinding."""

    url: str
    hostname: str
    port: int
    resolved_ips: tuple[str, ...]


class MCPUrlValidator:
    """Validates MCP server endpoint URLs against SSRF, scheme, and network policies."""

    def __init__(self, settings: Settings) -> None:
        self._is_production = settings.app_env == "production"
        self._allow_private_networks = settings.mcp_allow_private_networks
        self._allowed_hosts = [
            h.strip().lower() for h in settings.mcp_allowed_hosts.split(",") if h.strip()
        ]
        self._allowed_cidrs: list[IPNet] = []
        for cidr in settings.mcp_allowed_cidrs.split(","):
            cleaned = cidr.strip()
            if cleaned:
                self._allowed_cidrs.append(ipaddress.ip_network(cleaned, strict=False))

    def _is_host_allowlisted(self, hostname: str) -> bool:
        lowered = hostname.lower()
        return any(fnmatch.fnmatch(lowered, pattern) for pattern in self._allowed_hosts)

    def _is_ip_allowlisted(self, ip: IPAddr) -> bool:
        return any(ip in net for net in self._allowed_cidrs)

    def _check_ip_allowed(self, ip: IPAddr, hostname: str) -> None:
        # Block unspecified, multicast, and metadata/link-local unless CIDR-allowlisted
        if ip.is_unspecified or ip.is_multicast:
            raise MCPValidationError(
                "MCP endpoint resolved to a disallowed unspecified or multicast IP address."
            )
        if any(ip in net for net in _METADATA_NETS) and not self._is_ip_allowlisted(ip):
            raise MCPValidationError(
                "MCP endpoint resolved to a restricted link-local/metadata IP address."
            )
        if ip.is_loopback and not (
            self._is_host_allowlisted(hostname) or self._is_ip_allowlisted(ip)
        ):
            raise MCPValidationError(
                "MCP endpoint resolved to a restricted loopback IP address."
            )
        if ip.is_private and not (
            self._allow_private_networks
            or self._is_host_allowlisted(hostname)
            or self._is_ip_allowlisted(ip)
        ):
            raise MCPValidationError(
                "MCP endpoint resolved to a private network IP not in the MCP allowlist."
            )

    def validate_url_syntax(self, endpoint_url: str) -> tuple[str, str, int]:
        """Validate scheme, embedded credentials, and hostname syntax (without DNS)."""
        parsed = urlparse(endpoint_url.strip())
        if parsed.username is not None or parsed.password is not None:
            raise MCPValidationError("MCP endpoint URL must not contain embedded credentials.")
        scheme = parsed.scheme.lower()
        if self._is_production:
            if scheme != "https":
                raise MCPValidationError("Production environment requires HTTPS MCP endpoints.")
        elif scheme not in ("http", "https"):
            raise MCPValidationError("MCP endpoint URL must use http or https scheme.")

        if not parsed.hostname:
            raise MCPValidationError("MCP endpoint URL must include a valid hostname.")

        port = parsed.port or (443 if scheme == "https" else 80)
        return parsed.geturl(), parsed.hostname, port

    def validate_and_resolve(self, endpoint_url: str) -> ValidatedEndpoint:
        """Validate URL syntax, resolve DNS, and enforce SSRF IP/network policy."""
        clean_url, hostname, port = self.validate_url_syntax(endpoint_url)

        # If hostname is an IP literal, validate directly
        try:
            literal_ip = ipaddress.ip_address(hostname)
            self._check_ip_allowed(literal_ip, hostname)
            return ValidatedEndpoint(
                url=clean_url,
                hostname=hostname,
                port=port,
                resolved_ips=(str(literal_ip),),
            )
        except ValueError:
            pass

        try:
            addr_infos = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
        except socket.gaierror as exc:
            raise MCPValidationError(
                f"Unable to resolve MCP endpoint hostname '{hostname}'."
            ) from exc

        resolved: list[str] = []
        for info in addr_infos:
            raw_ip = str(info[4][0])
            ip_obj = ipaddress.ip_address(raw_ip)
            self._check_ip_allowed(ip_obj, hostname)
            if raw_ip not in resolved:
                resolved.append(raw_ip)

        if not resolved:
            raise MCPValidationError(f"No valid IP addresses resolved for '{hostname}'.")

        return ValidatedEndpoint(
            url=clean_url,
            hostname=hostname,
            port=port,
            resolved_ips=tuple(resolved),
        )

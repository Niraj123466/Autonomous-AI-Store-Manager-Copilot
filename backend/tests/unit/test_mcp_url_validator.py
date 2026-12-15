"""Unit tests for SSRF and outbound URL validation."""

import pytest

from app.adapters.exceptions import MCPValidationError
from app.core.config import Settings
from app.services.mcp_url_validator import MCPUrlValidator


def test_rejects_embedded_credentials_and_http_in_production() -> None:
    prod_validator = MCPUrlValidator(Settings(app_env="production"))
    with pytest.raises(MCPValidationError, match="embedded credentials"):
        prod_validator.validate_and_resolve("https://user:pass@mcp.example.com/mcp")
    with pytest.raises(MCPValidationError, match="HTTPS"):
        prod_validator.validate_and_resolve("http://mcp.example.com/mcp")


def test_blocks_metadata_loopback_and_private_ips() -> None:
    validator = MCPUrlValidator(Settings(app_env="development"))
    with pytest.raises(MCPValidationError, match="metadata"):
        validator.validate_and_resolve("http://169.254.169.254/latest/meta-data")
    with pytest.raises(MCPValidationError, match="loopback"):
        validator.validate_and_resolve("http://127.0.0.1:8080/mcp")
    with pytest.raises(MCPValidationError, match="private network"):
        validator.validate_and_resolve("http://10.0.0.5:8080/mcp")


def test_allows_kubernetes_allowlisted_host_or_cidr() -> None:
    validator = MCPUrlValidator(
        Settings(
            app_env="development",
            mcp_allowed_hosts="*.svc.cluster.local",
            mcp_allowed_cidrs="10.244.0.0/16",
        )
    )
    validated = validator.validate_and_resolve("http://10.244.1.25:8080/mcp")
    assert validated.resolved_ips == ("10.244.1.25",)


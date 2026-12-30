"""Unit tests for SSRF and outbound URL validation."""

import pytest

from app.adapters.exceptions import MCPValidationError
from app.core.config import Settings
from app.services.mcp_url_validator import MCPUrlValidator


def test_rejects_embedded_credentials_and_http_in_production() -> None:
    prod_validator = MCPUrlValidator(Settings(_env_file=None, app_env="production"))  # type: ignore[call-arg]
    with pytest.raises(MCPValidationError, match="embedded credentials"):
        prod_validator.validate_and_resolve("https://user:pass@mcp.example.com/mcp")
    with pytest.raises(MCPValidationError, match="HTTPS"):
        prod_validator.validate_and_resolve("http://mcp.example.com/mcp")


def test_blocks_metadata_loopback_and_private_ips() -> None:
    validator = MCPUrlValidator(
        Settings(
            _env_file=None,  # type: ignore[call-arg]
            app_env="development",
            mcp_allow_private_networks=False,
            mcp_allowed_hosts="",
            mcp_allowed_cidrs="",
        )
    )
    with pytest.raises(MCPValidationError, match="metadata"):
        validator.validate_and_resolve("http://169.254.169.254/latest/meta-data")
    with pytest.raises(MCPValidationError, match="loopback"):
        validator.validate_and_resolve("http://127.0.0.1:8080/mcp")
    with pytest.raises(MCPValidationError, match="private network"):
        validator.validate_and_resolve("http://10.0.0.5:8080/mcp")

    # Explicitly enabled private/loopback networking allows allowlisted local hosts
    dev_allowed = MCPUrlValidator(
        Settings(
            _env_file=None,  # type: ignore[call-arg]
            app_env="development",
            mcp_allow_private_networks=True,
            mcp_allowed_hosts="127.0.0.1,localhost",
        )
    )
    assert dev_allowed.validate_and_resolve("http://127.0.0.1:9000/mcp").resolved_ips == (
        "127.0.0.1",
    )


def test_allows_kubernetes_allowlisted_host_or_cidr() -> None:
    validator = MCPUrlValidator(
        Settings(
            _env_file=None,  # type: ignore[call-arg]
            app_env="development",
            mcp_allow_private_networks=False,
            mcp_allowed_hosts="*.svc.cluster.local",
            mcp_allowed_cidrs="10.244.0.0/16",
        )
    )
    validated = validator.validate_and_resolve("http://10.244.1.25:8080/mcp")
    assert validated.resolved_ips == ("10.244.1.25",)


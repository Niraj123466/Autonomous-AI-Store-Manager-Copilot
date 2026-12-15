"""Integration tests for US1: MCP server registration, validation, SSRF, and secret redaction."""

import uuid

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.mcp.streamable_http import StreamableHttpMCPTransport
from app.api.v1.mcp import get_mcp_server_service
from app.core.config import Settings
from app.models.audit_log import AuditLog
from app.services.mcp_server_service import MCPServerService

from .helpers_mcp import (
    create_mcp_test_context,
    login_headers,
    make_mock_mcp_transport,
)


def test_register_validate_and_redact_secrets(
    client: TestClient, db_session: Session
) -> None:
    suffix = uuid.uuid4().hex[:8]
    ctx = create_mcp_test_context(db_session, suffix=suffix)
    headers = login_headers(client, ctx["admin"].email)

    fernet_key = Fernet.generate_key().decode("utf-8")
    settings = Settings(
        app_env="development",
        mcp_credentials_encryption_key=f"v1:{fernet_key}",
        mcp_allowed_hosts="mock-erp.internal",
    )
    mock_transport = StreamableHttpMCPTransport(
        http_transport=make_mock_mcp_transport(tools_provider=list)
    )
    svc = MCPServerService(settings=settings, transport_override=mock_transport)
    client.app.dependency_overrides[get_mcp_server_service] = lambda: svc  # type: ignore[attr-defined]

    try:
        # SSRF rejection: embedded credentials
        bad_resp = client.post(
            "/api/v1/mcp/servers",
            headers=headers,
            json={
                "name": "bad-ssrf",
                "endpoint_url": "http://user:pass@127.0.0.1:9000/mcp",
            },
        )
        assert bad_resp.status_code == 422

        # Register valid server with encrypted Bearer token
        reg_resp = client.post(
            "/api/v1/mcp/servers",
            headers=headers,
            json={
                "name": f"erp-{suffix}",
                "store_id": str(ctx["store"].id),
                "transport_type": "streamable_http",
                "endpoint_url": "https://1.1.1.1/mcp",
                "auth_config": {
                    "auth_type": "bearer",
                    "secret_mode": "encrypted_db",
                    "secret_value": "top-secret-bearer-token",
                },
            },
        )
        assert reg_resp.status_code == 201, reg_resp.text
        data = reg_resp.json()
        assert data["health_status"] == "pending"
        assert data["auth_summary"]["has_secret"] is True
        assert "top-secret-bearer-token" not in reg_resp.text
        assert "ciphertext" not in reg_resp.text

        # Validate connection
        val_resp = client.post(f"/api/v1/mcp/servers/{data['id']}/validate", headers=headers)
        assert val_resp.status_code == 200, val_resp.text
        assert val_resp.json()["health_status"] == "healthy"

        # Audit logs recorded without plaintext secret
        audits = list(
            db_session.scalars(
                select(AuditLog).where(AuditLog.target_id == data["id"])
            ).all()
        )
        assert len(audits) >= 2
        assert all("top-secret-bearer-token" not in str(a.details_json) for a in audits)
    finally:
        client.app.dependency_overrides.pop(get_mcp_server_service, None)  # type: ignore[attr-defined]

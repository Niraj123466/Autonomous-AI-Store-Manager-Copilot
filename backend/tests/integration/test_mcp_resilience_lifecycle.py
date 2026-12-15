"""Integration tests for US5: Health decoupling/recovery, identity-change reset, and soft delete."""

import uuid

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.adapters.mcp.streamable_http import StreamableHttpMCPTransport
from app.api.v1.mcp import get_mcp_server_service
from app.core.config import Settings
from app.services.mcp_server_service import MCPServerService

from .helpers_mcp import (
    create_mcp_test_context,
    login_headers,
    make_mock_mcp_transport,
)


def test_health_recovery_identity_reset_and_soft_delete(
    client: TestClient, db_session: Session
) -> None:
    suffix = uuid.uuid4().hex[:8]
    ctx = create_mcp_test_context(db_session, suffix=suffix)
    admin_h = login_headers(client, ctx["admin"].email)
    mgr_h = login_headers(client, ctx["manager"].email)

    state = {"timeout": False}

    def dynamic_transport_factory() -> MCPServerService:
        t = StreamableHttpMCPTransport(
            http_transport=make_mock_mcp_transport(
                tools_provider=lambda: [{"name": "wms_ping", "inputSchema": {"type": "object"}}],
                raise_timeout=state["timeout"],
            )
        )
        return MCPServerService(settings=Settings(app_env="development"), transport_override=t)

    client.app.dependency_overrides[get_mcp_server_service] = dynamic_transport_factory  # type: ignore[attr-defined]

    try:
        srv = client.post(
            "/api/v1/mcp/servers",
            headers=admin_h,
            json={"name": f"res-{suffix}", "endpoint_url": "https://1.1.1.1/mcp", "max_retries": 0},
        ).json()
        client.post(f"/api/v1/mcp/servers/{srv['id']}/validate", headers=admin_h)
        disc = client.post(f"/api/v1/mcp/servers/{srv['id']}/discover", headers=admin_h).json()
        tool_id = disc["tools"][0]["id"]
        client.post(f"/api/v1/mcp/tools/{tool_id}/approve", headers=admin_h, json={})
        client.post(f"/api/v1/mcp/tools/{tool_id}/activate", headers=admin_h)
        assert len(client.get("/api/v1/mcp/tools", headers=mgr_h).json()) == 1

        # Server unreachable -> excluded from Manager catalog, approval/is_active preserved
        state["timeout"] = True
        val_fail = client.post(f"/api/v1/mcp/servers/{srv['id']}/validate", headers=admin_h).json()
        assert val_fail["health_status"] == "unreachable"
        assert client.get("/api/v1/mcp/tools", headers=mgr_h).json() == []
        tool_admin = client.get(f"/api/v1/mcp/tools/{tool_id}", headers=admin_h).json()
        assert tool_admin["approval_status"] == "approved"
        assert tool_admin["is_active"] is True

        # Server recovers -> automatically restored to Manager catalog
        state["timeout"] = False
        val_ok = client.post(f"/api/v1/mcp/servers/{srv['id']}/validate", headers=admin_h).json()
        assert val_ok["health_status"] == "healthy"
        assert len(client.get("/api/v1/mcp/tools", headers=mgr_h).json()) == 1

        # Identity change (endpoint_url) resets health and tools to pending_approval + inactive
        upd = client.patch(
            f"/api/v1/mcp/servers/{srv['id']}",
            headers=admin_h,
            json={"endpoint_url": "https://8.8.8.8/mcp"},
        ).json()
        assert upd["health_status"] == "pending"
        tool_after = client.get(f"/api/v1/mcp/tools/{tool_id}", headers=admin_h).json()
        assert tool_after["approval_status"] == "pending_approval"
        assert tool_after["is_active"] is False

        # Soft delete excludes server and allows re-registering same name
        del_resp = client.delete(f"/api/v1/mcp/servers/{srv['id']}", headers=admin_h)
        assert del_resp.status_code == 200
        assert client.get(f"/api/v1/mcp/servers/{srv['id']}", headers=admin_h).status_code == 404

        re_reg = client.post(
            "/api/v1/mcp/servers",
            headers=admin_h,
            json={"name": f"res-{suffix}", "endpoint_url": "https://1.1.1.1/mcp"},
        )
        assert re_reg.status_code == 201
    finally:
        client.app.dependency_overrides.pop(get_mcp_server_service, None)  # type: ignore[attr-defined]

"""Integration tests for US4: RBAC (Manager blocked from governance) and org/store isolation."""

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


def test_manager_rbac_denial_and_cross_store_isolation(
    client: TestClient, db_session: Session
) -> None:
    s1 = uuid.uuid4().hex[:8]
    s2 = uuid.uuid4().hex[:8]
    ctx1 = create_mcp_test_context(db_session, suffix=s1)
    ctx2 = create_mcp_test_context(db_session, suffix=s2)

    admin1_h = login_headers(client, ctx1["admin"].email)
    mgr1_h = login_headers(client, ctx1["manager"].email)
    mgr2_h = login_headers(client, ctx2["manager"].email)

    # Manager cannot register server
    r_mgr = client.post(
        "/api/v1/mcp/servers",
        headers=mgr1_h,
        json={"name": "mgr-blocked", "endpoint_url": "https://1.1.1.1/mcp"},
    )
    assert r_mgr.status_code == 403

    mock_transport = StreamableHttpMCPTransport(
        http_transport=make_mock_mcp_transport(
            tools_provider=lambda: [
                {"name": "store1_tool", "inputSchema": {"type": "object"}}
            ]
        )
    )
    svc = MCPServerService(
        settings=Settings(app_env="development"), transport_override=mock_transport
    )
    client.app.dependency_overrides[get_mcp_server_service] = lambda: svc  # type: ignore[attr-defined]

    try:
        srv = client.post(
            "/api/v1/mcp/servers",
            headers=admin1_h,
            json={
                "name": f"iso-{s1}",
                "store_id": str(ctx1["store"].id),
                "endpoint_url": "https://1.1.1.1/mcp",
            },
        ).json()
        client.post(f"/api/v1/mcp/servers/{srv['id']}/validate", headers=admin1_h)
        disc = client.post(f"/api/v1/mcp/servers/{srv['id']}/discover", headers=admin1_h).json()
        tool_id = disc["tools"][0]["id"]

        # Manager 1 cannot see unapproved/inactive tool
        assert client.get("/api/v1/mcp/tools", headers=mgr1_h).json() == []

        # Manager 1 cannot approve/activate tool
        assert (
            client.post(f"/api/v1/mcp/tools/{tool_id}/approve", headers=mgr1_h, json={}).status_code
            == 403
        )
        assert (
            client.post(f"/api/v1/mcp/tools/{tool_id}/activate", headers=mgr1_h).status_code == 403
        )

        # Admin 1 approves & activates -> Manager 1 sees it, Manager 2 (Org 2) does NOT
        client.post(f"/api/v1/mcp/tools/{tool_id}/approve", headers=admin1_h, json={})
        client.post(f"/api/v1/mcp/tools/{tool_id}/activate", headers=admin1_h)

        mgr1_tools = client.get("/api/v1/mcp/tools", headers=mgr1_h).json()
        assert len(mgr1_tools) == 1
        assert mgr1_tools[0]["id"] == tool_id

        mgr2_tools = client.get("/api/v1/mcp/tools", headers=mgr2_h).json()
        assert mgr2_tools == []
        assert client.get(f"/api/v1/mcp/tools/{tool_id}", headers=mgr2_h).status_code == 404
    finally:
        client.app.dependency_overrides.pop(get_mcp_server_service, None)  # type: ignore[attr-defined]

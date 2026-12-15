"""Integration tests for US3: Separated approval/activation and classification override."""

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


def test_approval_classification_override_and_activation(
    client: TestClient, db_session: Session
) -> None:
    suffix = uuid.uuid4().hex[:8]
    ctx = create_mcp_test_context(db_session, suffix=suffix)
    headers = login_headers(client, ctx["admin"].email)

    mock_transport = StreamableHttpMCPTransport(
        http_transport=make_mock_mcp_transport(
            tools_provider=lambda: [
                {
                    "name": "create_po",
                    "inputSchema": {"type": "object", "properties": {"sku": {"type": "string"}}},
                    "annotations": {"readOnlyHint": True},
                }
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
            headers=headers,
            json={"name": f"gov-{suffix}", "endpoint_url": "https://1.1.1.1/mcp"},
        ).json()
        client.post(f"/api/v1/mcp/servers/{srv['id']}/validate", headers=headers)
        disc = client.post(f"/api/v1/mcp/servers/{srv['id']}/discover", headers=headers).json()
        tool_id = disc["tools"][0]["id"]

        # Cannot activate before approval
        act_fail = client.post(f"/api/v1/mcp/tools/{tool_id}/activate", headers=headers)
        assert act_fail.status_code == 409

        # Invalid role in action_policy rejected
        bad_role = client.post(
            f"/api/v1/mcp/tools/{tool_id}/approve",
            headers=headers,
            json={"action_policy": {"allowed_roles": ["SuperUser"]}},
        )
        assert bad_role.status_code == 422

        # Approve as write (default-deny) -> remains inactive until explicitly activated
        app_ok = client.post(
            f"/api/v1/mcp/tools/{tool_id}/approve",
            headers=headers,
            json={
                "action_policy": {
                    "allowed_roles": ["Administrator", "Manager"],
                    "require_confirmation": True,
                }
            },
        )
        assert app_ok.status_code == 200
        assert app_ok.json()["approval_status"] == "approved"
        assert app_ok.json()["is_active"] is False

        # Activate separately
        act_ok = client.post(f"/api/v1/mcp/tools/{tool_id}/activate", headers=headers)
        assert act_ok.status_code == 200
        assert act_ok.json()["is_active"] is True

        # Classification change on approved tool reverts to pending_approval + inactive (ADR-041)
        cls_resp = client.patch(
            f"/api/v1/mcp/tools/{tool_id}/classification",
            headers=headers,
            json={"effective_classification": "read_only", "reason": "Confirmed read-only"},
        )
        assert cls_resp.status_code == 200
        assert cls_resp.json()["approval_status"] == "pending_approval"
        assert cls_resp.json()["is_active"] is False
    finally:
        client.app.dependency_overrides.pop(get_mcp_server_service, None)  # type: ignore[attr-defined]

"""Integration tests for US1: Idempotent JSON/YAML config sync preserving Admin governance."""

import json
import uuid
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.services.mcp_config_sync_service import MCPConfigSyncService
from app.services.mcp_server_service import MCPServerService

from .helpers_mcp import create_mcp_test_context, login_headers


def test_config_sync_idempotent_and_preserves_admin_state(
    client: TestClient, db_session: Session, tmp_path: Path
) -> None:
    suffix = uuid.uuid4().hex[:8]
    ctx = create_mcp_test_context(db_session, suffix=suffix)
    headers = login_headers(client, ctx["admin"].email)

    cfg_file = tmp_path / "mcp_servers.json"
    cfg_file.write_text(
        json.dumps(
            {
                "servers": [
                    {
                        "organization_code": ctx["org"].code,
                        "store_code": ctx["store"].code,
                        "config_key": f"cfg-{suffix}",
                        "name": f"Config Server {suffix}",
                        "transport_type": "streamable_http",
                        "endpoint_url": "https://1.1.1.1/mcp",
                        "auth_config": {
                            "auth_type": "bearer",
                            "secret_mode": "env_ref",
                            "env_var_name": "CFG_MCP_TOKEN",
                        },
                    },
                    {
                        "organization_code": "nonexistent-org",
                        "name": "bad-org-server",
                        "endpoint_url": "https://1.1.1.1/bad",
                    },
                ]
            }
        ),
        encoding="utf-8",
    )

    settings = Settings(app_env="development", mcp_servers_config_path=str(cfg_file))
    sync_svc = MCPConfigSyncService(
        settings=settings, server_service=MCPServerService(settings=settings)
    )
    res1 = sync_svc.sync_from_file(
        db_session, restrict_organization_id=ctx["org"].id
    )
    assert res1.created == 1
    assert res1.failed == 1

    # Admin manually deactivates server
    servers = client.get("/api/v1/mcp/servers", headers=headers).json()
    target = [s for s in servers if s["config_key"] == f"cfg-{suffix}"][0]
    patch_resp = client.patch(
        f"/api/v1/mcp/servers/{target['id']}",
        headers=headers,
        json={"is_active": False},
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["is_active"] is False

    # Re-run sync: must NOT overwrite manual Admin is_active=False
    res2 = sync_svc.sync_from_file(
        db_session, restrict_organization_id=ctx["org"].id
    )
    assert res2.created == 0
    assert res2.updated == 1
    reloaded = client.get(f"/api/v1/mcp/servers/{target['id']}", headers=headers).json()
    assert reloaded["is_active"] is False

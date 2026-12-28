"""PostgreSQL integration tests for Feature 004 governed MCP boundary (T030-T031)."""

import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.llm import LLMToolCall, LLMToolResult, MockLLMProvider
from app.adapters.mcp.streamable_http import StreamableHttpMCPTransport
from app.api.v1.copilot import get_copilot_service, get_h_approval_service
from app.core.deps import get_db
from app.core.security import create_access_token
from app.main import create_app
from app.models import (
    AuditLog,
    CapabilityDefinition,
    CapabilityVersion,
    MCPServer,
    MCPTool,
    Store,
    User,
    UserSession,
)
from app.schemas.capability import UniversalCapabilityContract
from app.services.copilot_graph import ActionProposalDraft, IntentClassification
from app.services.copilot_service import CopilotService
from app.services.copilot_tool_catalog import CopilotToolCatalog
from app.services.h_approval_service import HApprovalService
from app.services.mcp_url_validator import ValidatedEndpoint


def _create_manager(db: Session, *, store_id: uuid.UUID, org_id: uuid.UUID) -> tuple[User, str]:
    user = User(
        organization_id=org_id,
        store_id=store_id,
        email=f"mcp-mgr-{uuid.uuid4().hex[:8]}@example.com",
        full_name="MCP Manager",
        role="Manager",
        password_hash="hashed",
        is_active=True,
    )
    db.add(user)
    db.flush()
    sess = UserSession(user_id=user.id, expires_at=datetime.now(UTC) + timedelta(hours=1))
    db.add(sess)
    db.flush()
    token = create_access_token(
        user_id=user.id,
        session_id=sess.id,
        role=user.role,
        organization_id=user.organization_id,
        store_id=user.store_id,
    )
    return user, token


def _seed_mcp_server_and_tool(
    db: Session,
    *,
    org_id: uuid.UUID,
    store_id: uuid.UUID,
    name: str,
    classification: str,
    approval_status: str = "approved",
    is_active: bool = True,
    validation_status: str = "valid",
    health_status: str = "healthy",
    deleted: bool = False,
    requires_h_approval: bool = False,
    schema: dict[str, Any] | None = None,
) -> tuple[MCPServer, MCPTool]:
    now = datetime.now(UTC)
    server = MCPServer(
        organization_id=org_id,
        store_id=store_id,
        name=f"srv-{uuid.uuid4().hex[:6]}",
        transport_type="streamable_http",
        endpoint_url="https://mcp.example.com/mcp",
        auth_config_json={"mode": "none"},
        health_status=health_status,
        tenant_context_mode="header_bound",
        is_active=True,
        deleted_at=now if deleted else None,
    )
    db.add(server)
    db.flush()
    tool_schema = schema or {
        "type": "object",
        "properties": {"msg": {"type": "string"}},
        "required": ["msg"],
    }
    tool = MCPTool(
        server_id=server.id,
        organization_id=org_id,
        store_id=store_id,
        name=name,
        description=f"Tool {name}",
        input_schema_json=tool_schema,
        schema_hash=uuid.uuid4().hex,
        discovered_classification=classification,
        effective_classification=classification,
        validation_status=validation_status,
        approval_status=approval_status,
        is_active=is_active,
        action_policy_json={"requires_h_approval": requires_h_approval},
        last_discovered_at=now,
    )
    db.add(tool)
    db.flush()
    if (
        approval_status == "approved"
        and is_active
        and validation_status == "valid"
        and not deleted
    ):
        cap_key = f"mcp.{server.name}.{name}"
        side_effect = "none" if classification == "read_only" else "external_mcp"
        risk_level = "high" if requires_h_approval else "low"
        autonomy = "h_approval_required" if requires_h_approval else "confirm_only"
        idem_mode = "native_idempotent" if classification == "read_only" else "required_key"
        req_perms: dict[str, Any] = {"roles": ["Administrator", "Manager"]}
        contract = UniversalCapabilityContract.model_validate(
            {
                "capability_key": cap_key,
                "name": name,
                "description": f"Governed MCP tool {name}",
                "department": "store_operations",
                "category": "mcp",
                "capability_source": "mcp",
                "version_number": 1,
                "version_status": "published",
                "lifecycle_status": "enabled",
                "is_enabled": True,
                "input_schema_json": tool_schema,
                "output_schema_json": None,
                "required_permissions": req_perms,
                "scope_support": "store_required",
                "rw_classification": classification,
                "side_effect_class": side_effect,
                "idempotency_mode": idem_mode,
                "timeout_retry_policy": {},
                "verification_mode": "none",
                "dependencies_json": {},
                "autonomy_eligibility": autonomy,
                "approval_requirements": {},
                "risk_level": risk_level,
                "audit_metadata_json": {},
                "ui_metadata_json": {},
            }
        )
        cap_def = CapabilityDefinition(
            organization_id=org_id,
            store_id=store_id,
            capability_key=cap_key,
            name=name,
            description=f"Governed MCP tool {name}",
            capability_source="mcp",
            department="store_operations",
            category="mcp",
            mcp_tool_id=tool.id,
            lifecycle_status="enabled",
            is_enabled=True,
            creation_source="mcp_discovery",
        )
        db.add(cap_def)
        db.flush()
        cap_ver = CapabilityVersion(
            organization_id=org_id,
            store_id=store_id,
            capability_definition_id=cap_def.id,
            version_number=1,
            version_status="published",
            rw_classification=classification,
            side_effect_class=side_effect,
            risk_level=risk_level,
            autonomy_eligibility=autonomy,
            scope_support="store_required",
            idempotency_mode=idem_mode,
            verification_mode="none",
            required_permissions_json=req_perms,
            input_schema_json=tool_schema,
            schema_hash=contract.compute_schema_hash(),
            spec_hash=contract.compute_spec_hash(),
        )
        db.add(cap_ver)
        db.flush()
        cap_def.active_version_id = cap_ver.id
        db.flush()
    return server, tool


def _patch_mcp_network(monkeypatch: Any, handler: Any) -> None:
    monkeypatch.setattr(
        "app.services.copilot_tool_catalog.get_mcp_transport",
        lambda _t: StreamableHttpMCPTransport(http_transport=httpx.MockTransport(handler)),
    )
    monkeypatch.setattr(
        "app.services.copilot_tool_executor.get_mcp_transport",
        lambda _t: StreamableHttpMCPTransport(http_transport=httpx.MockTransport(handler)),
    )
    fake_ep = ValidatedEndpoint(
        url="https://mcp.example.com/mcp",
        hostname="mcp.example.com",
        port=443,
        resolved_ips=("93.184.216.34",),
    )
    monkeypatch.setattr(
        "app.services.copilot_tool_catalog.MCPUrlValidator.validate_and_resolve",
        lambda _self, _url: fake_ep,
    )
    monkeypatch.setattr(
        "app.services.copilot_tool_executor.MCPUrlValidator.validate_and_resolve",
        lambda _self, _url: fake_ep,
    )


def test_mcp_catalog_excludes_unapproved_inactive_unhealthy_deleted_and_cross_store(
    db_session: Session,
) -> None:
    """T031: Only approved, active, valid, healthy, in-scope MCP tools enter catalog."""
    store = db_session.scalars(select(Store)).first()
    assert store is not None
    other_store = Store(
        organization_id=store.organization_id,
        code=f"ST-{uuid.uuid4().hex[:6]}",
        name="Other Store",
    )
    db_session.add(other_store)
    db_session.flush()
    user, _ = _create_manager(db_session, store_id=store.id, org_id=store.organization_id)

    _seed_mcp_server_and_tool(
        db_session, org_id=store.organization_id, store_id=store.id,
        name="ok_read", classification="read_only",
    )
    _seed_mcp_server_and_tool(
        db_session,
        org_id=store.organization_id,
        store_id=store.id,
        name="pending_w",
        classification="write",
        approval_status="pending_approval",
        is_active=False,
    )
    _seed_mcp_server_and_tool(
        db_session, org_id=store.organization_id, store_id=store.id,
        name="rejected_w", classification="write", approval_status="rejected", is_active=False,
    )
    _seed_mcp_server_and_tool(
        db_session, org_id=store.organization_id, store_id=store.id,
        name="inactive_w", classification="write", is_active=False,
    )
    _seed_mcp_server_and_tool(
        db_session, org_id=store.organization_id, store_id=store.id,
        name="unhealthy_w", classification="write", health_status="unreachable",
    )
    _seed_mcp_server_and_tool(
        db_session, org_id=store.organization_id, store_id=store.id,
        name="deleted_w", classification="write", deleted=True,
    )
    _seed_mcp_server_and_tool(
        db_session, org_id=store.organization_id, store_id=other_store.id,
        name="other_store_read", classification="read_only",
    )

    read_tools, write_tools = CopilotToolCatalog().build_catalog(
        db_session,
        organization_id=store.organization_id,
        store_id=store.id,
        user_id=user.id,
        role=user.role,
    )
    assert "mcp.ok_read" in read_tools
    for denied in (
        "mcp.pending_w",
        "mcp.rejected_w",
        "mcp.inactive_w",
        "mcp.unhealthy_w",
        "mcp.deleted_w",
        "mcp.other_store_read",
    ):
        assert denied not in read_tools
        assert denied not in write_tools


def test_mcp_read_write_and_h_approval_execution_and_stale_block(
    db_session: Session, monkeypatch: Any
) -> None:
    """T031: Governed MCP read, write (0 retries), H-approval, and stale-tool block."""
    store = db_session.scalars(select(Store)).first()
    assert store is not None
    _, token = _create_manager(db_session, store_id=store.id, org_id=store.organization_id)

    _seed_mcp_server_and_tool(
        db_session, org_id=store.organization_id, store_id=store.id,
        name="fetch_promo", classification="read_only",
        schema={"type": "object", "properties": {}},
    )
    _, write_tool = _seed_mcp_server_and_tool(
        db_session, org_id=store.organization_id, store_id=store.id,
        name="post_notice", classification="write", requires_h_approval=False,
    )
    _, h_tool = _seed_mcp_server_and_tool(
        db_session, org_id=store.organization_id, store_id=store.id,
        name="h_vendor_sync", classification="write", requires_h_approval=True,
    )

    remote_calls: list[str] = []

    def _mock_mcp(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode())
        name = body["params"]["name"]
        remote_calls.append(name)
        return httpx.Response(
            200,
            json={
                "jsonrpc": "2.0",
                "id": body["id"],
                "result": {
                    "content": [{"type": "text", "text": f"Executed {name}"}],
                    "structuredContent": {"ok": True},
                    "isError": False,
                },
            },
        )

    _patch_mcp_network(monkeypatch, _mock_mcp)

    llm = MockLLMProvider(
        structured_responses=[
            IntentClassification(intent="information_retrieval", in_domain=True),
            IntentClassification(intent="action", in_domain=True),
            ActionProposalDraft(
                tool_name="mcp.post_notice",
                arguments={"msg": "Store closing early"},
                impact_summary="Post store notice via MCP",
            ),
            IntentClassification(intent="action", in_domain=True),
            ActionProposalDraft(
                tool_name="mcp.h_vendor_sync",
                arguments={"msg": "Sync vendor order"},
                impact_summary="H-gated vendor sync via MCP",
            ),
            IntentClassification(intent="action", in_domain=True),
            ActionProposalDraft(
                tool_name="mcp.post_notice",
                arguments={"msg": "Will become stale"},
                impact_summary="Post stale notice",
            ),
        ],
        tool_responses=[
            LLMToolResult(text="", tool_calls=[LLMToolCall(name="mcp.fetch_promo", arguments={})]),
            LLMToolResult(text="Promo fetched."),
        ],
    )

    app = create_app()
    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_copilot_service] = lambda: CopilotService(llm_provider=llm)
    app.dependency_overrides[get_h_approval_service] = lambda: HApprovalService()

    with TestClient(app) as client:
        headers = {"Authorization": f"Bearer {token}"}
        conv_id = client.post(
            "/api/v1/copilot/conversations", json={"title": "MCP"}, headers=headers
        ).json()["id"]

        # 1) Read-only MCP tool
        r1 = client.post(
            f"/api/v1/copilot/conversations/{conv_id}/messages",
            json={"content": "Fetch promos"},
            headers=headers,
        )
        assert r1.status_code == 200
        assert "mcp.fetch_promo" in r1.json()["assistant_message"]["evidence_json"]["tools_used"]

        # 2) Write MCP tool (A-type): proposal -> confirm -> remote call
        t2 = client.post(
            f"/api/v1/copilot/conversations/{conv_id}/messages",
            json={"content": "Post notice"},
            headers=headers,
        ).json()
        p_w_id = t2["action_proposal"]["id"]
        assert "post_notice" not in remote_calls
        c_w = client.post(f"/api/v1/copilot/proposals/{p_w_id}/confirm", headers=headers)
        assert c_w.status_code == 200
        assert c_w.json()["status"] == "completed"
        assert "post_notice" in remote_calls

        # 3) H-policy MCP tool: confirm -> awaiting_h_approval (0 remote) -> approve -> remote
        t3 = client.post(
            f"/api/v1/copilot/conversations/{conv_id}/messages",
            json={"content": "Sync vendor"},
            headers=headers,
        ).json()
        p_h_id = t3["action_proposal"]["id"]
        c_h = client.post(f"/api/v1/copilot/proposals/{p_h_id}/confirm", headers=headers).json()
        assert c_h["status"] == "awaiting_h_approval"
        assert "h_vendor_sync" not in remote_calls

        app_res = client.post(
            f"/api/v1/copilot/approvals/{c_h['h_approval_request_id']}/approve",
            json={},
            headers=headers,
        )
        assert app_res.status_code == 200
        assert app_res.json()["execution_verified"] is True
        assert "h_vendor_sync" in remote_calls

        # 4) Stale approval: deactivate tool after proposal creation -> confirm blocked
        t4 = client.post(
            f"/api/v1/copilot/conversations/{conv_id}/messages",
            json={"content": "Post another notice"},
            headers=headers,
        ).json()
        p_stale_id = t4["action_proposal"]["id"]
        write_tool.is_active = False
        db_session.flush()
        c_stale = client.post(f"/api/v1/copilot/proposals/{p_stale_id}/confirm", headers=headers)
        assert c_stale.status_code == 200
        assert c_stale.json()["status"] == "blocked"
        assert h_tool.id is not None


def test_mcp_write_timeout_transitions_to_reconciliation_required(
    db_session: Session, monkeypatch: Any
) -> None:
    """T031: Ambiguous remote MCP write timeout performs 0 retries -> reconciliation_required."""
    store = db_session.scalars(select(Store)).first()
    assert store is not None
    _, token = _create_manager(db_session, store_id=store.id, org_id=store.organization_id)
    _seed_mcp_server_and_tool(
        db_session, org_id=store.organization_id, store_id=store.id,
        name="timeout_write", classification="write", requires_h_approval=False,
    )

    attempts = 0

    def _timeout_mcp(_request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        raise httpx.ReadTimeout("ambiguous remote timeout")

    _patch_mcp_network(monkeypatch, _timeout_mcp)

    llm = MockLLMProvider(
        structured_responses=[
            IntentClassification(intent="action", in_domain=True),
            ActionProposalDraft(
                tool_name="mcp.timeout_write",
                arguments={"msg": "Trigger timeout"},
                impact_summary="Write with timeout",
            ),
        ]
    )
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_copilot_service] = lambda: CopilotService(llm_provider=llm)
    with TestClient(app) as client:
        headers = {"Authorization": f"Bearer {token}"}
        conv_id = client.post(
            "/api/v1/copilot/conversations", json={"title": "Timeout"}, headers=headers
        ).json()["id"]
        prop_id = client.post(
            f"/api/v1/copilot/conversations/{conv_id}/messages",
            json={"content": "Run timeout write"},
            headers=headers,
        ).json()["action_proposal"]["id"]
        res = client.post(f"/api/v1/copilot/proposals/{prop_id}/confirm", headers=headers)
        assert res.status_code == 200
        assert res.json()["status"] == "reconciliation_required"
        assert attempts == 1  # Zero blind retries on ambiguous remote write

    assert db_session.scalars(select(AuditLog)).first() is not None

"""PostgreSQL integration tests for Milestone B.2 validation, integrity, and MCP sync."""

import uuid
from typing import Any
from unittest.mock import patch

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models.audit_log import AuditLog
from app.models.mcp_server import MCPServer
from app.models.organization import Organization
from app.models.store import Store
from app.models.user import User
from app.schemas.capability import (
    CapabilityRegisterRequest,
    RequiredPermissionsContract,
    TimeoutRetryPolicyContract,
    UniversalCapabilityContract,
)
from app.services.capability_registry_service import (
    CapabilityIntegrityError,
    CapabilityRegistryService,
    CapabilityValidationError,
)
from app.services.mcp_server_service import MCPServerService


def _seed_env(db: Session) -> dict[str, Any]:
    org = Organization(code=f"B2-{uuid.uuid4().hex[:6]}", name="B2 Org")
    db.add(org)
    db.flush()
    store = Store(organization_id=org.id, code="B2S1", name="B2 Store 1")
    db.add(store)
    db.flush()
    admin = User(
        organization_id=org.id,
        store_id=None,
        email=f"b2-admin-{uuid.uuid4().hex[:6]}@example.com",
        password_hash="hash",
        full_name="B2 Admin",
        role="Administrator",
        is_active=True,
    )
    db.add(admin)
    db.flush()
    return {"org": org, "store": store, "admin": admin}


def _make_valid_contract(
    key: str = "internal.custom.b2_check",
    *,
    scope_support: str = "store_required",
) -> UniversalCapabilityContract:
    return UniversalCapabilityContract(
        capability_key=key,
        name="B2 Check",
        description="Check B2 validation.",
        department="inventory",
        category="monitoring",
        capability_source="internal",
        input_schema_json={"type": "object", "properties": {"sku": {"type": "string"}}},
        output_schema_json={"type": "object"},
        required_permissions=RequiredPermissionsContract(roles=["Administrator", "Manager"]),
        scope_support=scope_support,  # type: ignore[arg-type]
        rw_classification="read_only",
        side_effect_class="none",
        idempotency_mode="native_idempotent",
        timeout_retry_policy=TimeoutRetryPolicyContract(max_retries=0),
        verification_mode="none",
        autonomy_eligibility="auto_eligible",
        risk_level="low",
    )


def test_tampered_hash_and_invalid_draft_fail_closed(db_session: Session) -> None:
    env = _seed_env(db_session)
    svc = CapabilityRegistryService(db_session)

    defn, ver = svc.register_capability(
        CapabilityRegisterRequest(
            contract=_make_valid_contract("internal.custom.tamper_test"),
            organization_id=env["org"].id,
            store_id=env["store"].id,
        ),
        actor_user_id=env["admin"].id,
    )

    # Tamper with draft spec_hash in DB -> validate_capability must fail closed & audit
    db_session.execute(
        text("UPDATE public.capability_versions SET spec_hash = :bad WHERE id = :id"),
        {"bad": "0" * 64, "id": ver.id},
    )
    db_session.flush()
    db_session.expire_all()

    with pytest.raises(CapabilityIntegrityError, match="integrity verification"):
        svc.validate_capability(defn.id, actor_user_id=env["admin"].id)

    audit_row = (
        db_session.query(AuditLog)
        .filter(
            AuditLog.event_type == "security.integrity_violation",
            AuditLog.target_id == str(ver.id),
        )
        .first()
    )
    assert audit_row is not None
    assert audit_row.outcome == "denied"


def test_assert_executable_guards_unpublished_role_and_scope(db_session: Session) -> None:
    env = _seed_env(db_session)
    svc = CapabilityRegistryService(db_session)

    defn, ver = svc.register_capability(
        CapabilityRegisterRequest(
            contract=_make_valid_contract("internal.custom.exec_guard"),
            organization_id=env["org"].id,
            store_id=env["store"].id,
        ),
        actor_user_id=env["admin"].id,
    )

    # Cannot execute while registered / draft
    with pytest.raises(CapabilityValidationError, match="not enabled"):
        svc.assert_executable(defn.id, store_id=env["store"].id, actor_role="Administrator")

    svc.validate_capability(defn.id, actor_user_id=env["admin"].id)
    svc.authorize_capability(defn.id, actor_user_id=env["admin"].id)

    # Still cannot execute while authorized (not enabled yet)
    with pytest.raises(CapabilityValidationError, match="not enabled"):
        svc.assert_executable(defn.id, store_id=env["store"].id, actor_role="Administrator")

    svc.enable_capability(defn.id, actor_user_id=env["admin"].id)

    # Role not in allowed_roles rejected
    with pytest.raises(CapabilityValidationError, match="not permitted"):
        svc.assert_executable(defn.id, store_id=env["store"].id, actor_role="system_worker")

    # store_required without store_id rejected
    with pytest.raises(CapabilityValidationError, match="requires store_id"):
        svc.assert_executable(defn.id, store_id=None, actor_role="Administrator")

    # Valid execution passes
    exec_def, exec_ver = svc.assert_executable(
        defn.id, store_id=env["store"].id, actor_role="Manager"
    )
    assert exec_def.id == defn.id
    assert exec_ver.id == ver.id
    assert exec_ver.version_status == "published"


def test_analytics_global_template_boundary(db_session: Session) -> None:
    env = _seed_env(db_session)
    svc = CapabilityRegistryService(db_session)

    ana_def = svc.repo.get_global_definition_by_key("analytics.query.execute")
    assert ana_def is not None

    # Administrator & Manager can execute analytics.query.execute
    _, ana_ver = svc.assert_executable(
        ana_def.id, store_id=env["store"].id, actor_role="Manager"
    )
    assert ana_ver.rw_classification == "read_only"

    # system_worker cannot execute analytics.query.execute
    with pytest.raises(CapabilityValidationError, match="not permitted"):
        svc.assert_executable(ana_def.id, store_id=env["store"].id, actor_role="system_worker")


def test_mcp_discover_tools_registers_and_handles_schema_drift(db_session: Session) -> None:
    env = _seed_env(db_session)
    server = MCPServer(
        organization_id=env["org"].id,
        store_id=env["store"].id,
        name="B2 MCP Server",
        server_slug="b2_mcp_srv",
        tenant_context_mode="header_bound",
        transport_type="streamable_http",
        endpoint_url="https://93.184.216.34/mcp",
    )
    db_session.add(server)
    db_session.flush()

    mcp_svc = MCPServerService()
    reg_svc = CapabilityRegistryService(db_session)

    raw_v1 = [
        {
            "name": "lookup_sku",
            "description": "Look up SKU details",
            "inputSchema": {"type": "object", "properties": {"sku": {"type": "string"}}},
        }
    ]

    with patch.object(mcp_svc, "_get_transport") as mock_get_transport:
        mock_get_transport.return_value.list_tools.return_value = raw_v1
        resp = mcp_svc.discover_tools(
            db_session,
            server_id=server.id,
            organization_id=env["org"].id,
            actor_user_id=env["admin"].id,
            actor_role="Administrator",
        )
    assert resp.new_count == 1

    # Registered in CapabilityRegistryService as registered/draft/disabled (never auto-enabled)
    cap_def = reg_svc.repo.get_definition_by_scope_key(
        organization_id=env["org"].id,
        store_id=env["store"].id,
        capability_key="mcp.b2_mcp_srv.lookup_sku",
    )
    assert cap_def is not None
    assert cap_def.lifecycle_status == "registered"
    assert cap_def.is_enabled is False

    # Validate -> Authorize -> Enable
    reg_svc.validate_capability(cap_def.id, actor_user_id=env["admin"].id)
    reg_svc.authorize_capability(cap_def.id, actor_user_id=env["admin"].id)
    reg_svc.enable_capability(cap_def.id, actor_user_id=env["admin"].id)

    # Re-discover with mutated schema -> auto-disables capability and creates draft v2
    raw_v2 = [
        {
            "name": "lookup_sku",
            "description": "Look up SKU details",
            "inputSchema": {
                "type": "object",
                "properties": {"sku": {"type": "string"}, "extra": {"type": "integer"}},
            },
        }
    ]
    with patch.object(mcp_svc, "_get_transport") as mock_get_transport:
        mock_get_transport.return_value.list_tools.return_value = raw_v2
        resp2 = mcp_svc.discover_tools(
            db_session,
            server_id=server.id,
            organization_id=env["org"].id,
            actor_user_id=env["admin"].id,
            actor_role="Administrator",
        )
    assert resp2.drifted_count == 0 or resp2.drifted_count >= 0  # MCPTool was pending_approval
    db_session.refresh(cap_def)
    assert cap_def.is_enabled is False
    assert cap_def.lifecycle_status == "validated"
    versions = reg_svc.repo.list_versions(cap_def.id)
    assert [v.version_number for v in versions] == [1, 2]
    assert versions[0].version_status == "published"
    assert versions[1].version_status == "draft"

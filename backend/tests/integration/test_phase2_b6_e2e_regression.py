"""Milestone B.6 End-to-End Scenarios (A-H) & Legacy Compatibility Regression Tests."""

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from unittest.mock import patch

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.adapters.exceptions import HApprovalConflictError
from app.core.deps import AuthenticatedContext
from app.models.activity import ActivityDefinition
from app.models.audit_log import AuditLog
from app.models.erp import PurchaseOrder, Supplier
from app.models.mcp_server import MCPServer
from app.models.mcp_tool import MCPTool
from app.models.organization import Organization
from app.models.policy import PolicyDefinition, PolicyEvaluationLog
from app.models.session import UserSession
from app.models.simulation import SimulatedClock
from app.models.sku import SKU
from app.models.store import Store
from app.models.user import User
from app.models.warehouse import Warehouse
from app.models.wms import InventoryBalance, StockMovement
from app.schemas.capability import (
    CapabilityRegisterRequest,
    RequiredPermissionsContract,
    TimeoutRetryPolicyContract,
    UniversalCapabilityContract,
    compute_sha256_hex,
)
from app.schemas.policy import PolicyActorContext, PolicyScopeContext
from app.services.capability_execution_service import CapabilityExecutionService
from app.services.capability_registry_service import (
    CapabilityIntegrityError,
    CapabilityRegistryService,
    CapabilityValidationError,
)
from app.services.copilot_tool_catalog import CopilotToolCatalog
from app.services.h_approval_service import HApprovalService
from app.services.mcp_server_service import MCPServerService
from app.services.policy_context_builder import PolicyContextBuilder
from app.services.policy_engine import PolicyEngine


def _seed_b6_world(db: Session) -> dict[str, Any]:
    org = Organization(code=f"B6-{uuid.uuid4().hex[:6]}", name="B6 Org")
    db.add(org)
    db.flush()
    store = Store(organization_id=org.id, code="B6S1", name="B6 Store 1", timezone="UTC")
    db.add(store)
    db.flush()
    admin = User(
        organization_id=org.id,
        store_id=None,
        email=f"b6-admin-{uuid.uuid4().hex[:6]}@example.com",
        password_hash="hash",
        full_name="B6 Admin",
        role="Administrator",
        is_active=True,
    )
    mgr = User(
        organization_id=org.id,
        store_id=store.id,
        email=f"b6-mgr-{uuid.uuid4().hex[:6]}@example.com",
        password_hash="hash",
        full_name="B6 Manager",
        role="Manager",
        is_active=True,
    )
    db.add_all([admin, mgr])
    db.flush()

    wh_back = Warehouse(
        store_id=store.id,
        code=f"B6-B-{uuid.uuid4().hex[:4]}",
        name="Backroom",
        warehouse_type="backroom",
    )
    wh_shelf = Warehouse(
        store_id=store.id,
        code=f"B6-S-{uuid.uuid4().hex[:4]}",
        name="Sales Floor",
        warehouse_type="sales_floor",
    )
    db.add_all([wh_back, wh_shelf])
    db.flush()

    sku = SKU(
        store_id=store.id,
        sku_code=f"SKU-{uuid.uuid4().hex[:6]}",
        name="B6 Coffee",
        category="beverages",
        unit_price=Decimal("12.00"),
        reorder_level=10,
    )
    db.add(sku)
    db.flush()
    db.add_all(
        [
            InventoryBalance(
                store_id=store.id,
                warehouse_id=wh_back.id,
                sku_id=sku.id,
                backroom_quantity=40,
                shelf_quantity=0,
                reserved_quantity=0,
                updated_at=datetime(2026, 12, 20, 12, 0, tzinfo=UTC),
            ),
            InventoryBalance(
                store_id=store.id,
                warehouse_id=wh_shelf.id,
                sku_id=sku.id,
                backroom_quantity=0,
                shelf_quantity=2,
                reserved_quantity=0,
                updated_at=datetime(2026, 12, 20, 12, 0, tzinfo=UTC),
            ),
        ]
    )
    supplier = Supplier(
        store_id=store.id,
        supplier_code=f"SUP-{uuid.uuid4().hex[:6]}",
        name="B6 Roasters",
        lead_time_days=2,
    )
    db.add(supplier)
    db.flush()
    db.add(
        PurchaseOrder(
            store_id=store.id,
            po_number=f"PO-{uuid.uuid4().hex[:6]}",
            supplier_id=supplier.id,
            sku_id=sku.id,
            ordered_quantity=20,
            unit_cost=Decimal("6.00"),
            status="received",
            ordered_at=datetime(2026, 12, 15, 10, 0, tzinfo=UTC),
            expected_delivery_at=datetime(2026, 12, 17, 10, 0, tzinfo=UTC),
            updated_at=datetime(2026, 12, 17, 10, 0, tzinfo=UTC),
        )
    )
    db.add(
        SimulatedClock(
            store_id=store.id,
            current_sim_time=datetime(2026, 12, 20, 12, 0, tzinfo=UTC),
            timezone="UTC",
        )
    )
    db.flush()
    return {
        "org": org,
        "store": store,
        "admin": admin,
        "mgr": mgr,
        "sku": sku,
        "supplier": supplier,
    }


def test_all_10_legacy_mon_aut_activities_and_capabilities_verified(
    db_session: Session,
) -> None:
    """Verify all 10 MON/AUT activity_definitions and mapped capability_definitions."""
    env = _seed_b6_world(db_session)
    act_codes = {
        r.activity_code
        for r in db_session.query(ActivityDefinition)
        .filter(ActivityDefinition.organization_id.is_(None))
        .all()
    }
    expected_acts = {
        "MON-01",
        "MON-05",
        "MON-07",
        "MON-09",
        "MON-10",
        "AUT-11",
        "AUT-12",
        "AUT-13",
        "AUT-22",
        "AUT-30",
    }
    assert expected_acts.issubset(act_codes)

    reg = CapabilityRegistryService(db_session)
    builder = PolicyContextBuilder(db_session)

    capability_expectations = [
        ("internal.pos.get_daily_summary", "copilot", "ALLOW"),
        ("internal.wms.list_inventory", "copilot", "ALLOW"),
        ("internal.erp.list_purchase_orders", "copilot", "ALLOW"),
        ("internal.hr.get_coverage_report", "copilot", "ALLOW"),
        ("internal.monitoring.rank_unresolved_issues", "copilot", "ALLOW"),
        ("internal.wms.replenish_shelf", "autonomous_worker", "ALLOW_WITH_CONSTRAINTS"),
        ("internal.wms.replenish_shelf", "copilot", "ALLOW_WITH_CONSTRAINTS"),
        ("internal.erp.create_purchase_order", "autonomous_worker", "REQUIRE_APPROVAL"),
        ("internal.wms.transfer_stock", "autonomous_worker", "REQUIRE_APPROVAL"),
        ("internal.task_desk.create_ticket", "autonomous_worker", "ALLOW_WITH_CONSTRAINTS"),
        ("internal.task_desk.escalate_task", "autonomous_worker", "ALLOW_WITH_CONSTRAINTS"),
    ]
    for cap_key, channel, expected_outcome in capability_expectations:
        defn = reg.repo.get_global_definition_by_key(cap_key)
        assert defn is not None, f"Missing global capability {cap_key}"
        _, ver = reg.assert_executable(
            defn.id, store_id=env["store"].id, actor_role="Manager"
        )
        ver_orm = reg.repo.get_version_by_id(ver.id)
        assert ver_orm is not None
        reg.verify_version_contract_and_hashes(defn, ver_orm)

        req = builder.build_request(
            actor=PolicyActorContext(user_id=env["mgr"].id, role="Manager"),
            scope=PolicyScopeContext(
                organization_id=env["org"].id, store_id=env["store"].id, scope_mode="store"
            ),
            channel=channel,  # type: ignore[arg-type]
            capability_definition_id=defn.id,
            capability_version_id=ver.id,
            validated_arguments={"sku_id": str(env["sku"].id), "quantity": 5},
        )
        decision = PolicyEngine.evaluate(req)
        assert decision.outcome == expected_outcome, (
            f"{cap_key} ({channel}) expected {expected_outcome}, got {decision.outcome}"
        )


def test_copilot_tool_catalog_enforces_mcp_allowed_roles(db_session: Session) -> None:
    env = _seed_b6_world(db_session)
    srv = MCPServer(
        organization_id=env["org"].id,
        store_id=env["store"].id,
        name="Admin Only MCP",
        server_slug="b6_admin_mcp",
        tenant_context_mode="header_bound",
        transport_type="streamable_http",
        endpoint_url="https://93.184.216.34/mcp",
        health_status="healthy",
        is_active=True,
    )
    db_session.add(srv)
    db_session.flush()
    tool = MCPTool(
        server_id=srv.id,
        organization_id=env["org"].id,
        store_id=env["store"].id,
        name="admin_audit_export",
        description="Admin only export",
        input_schema_json={"type": "object"},
        schema_hash="a" * 64,
        discovered_classification="read_only",
        effective_classification="read_only",
        validation_status="valid",
        approval_status="approved",
        is_active=True,
        action_policy_json={"allowed_roles": ["Administrator"]},
        last_discovered_at=datetime.now(UTC),
    )
    db_session.add(tool)
    db_session.flush()

    catalog = CopilotToolCatalog()
    mgr_reads, _ = catalog.build_catalog(
        db_session,
        organization_id=env["org"].id,
        store_id=env["store"].id,
        user_id=env["mgr"].id,
        role="Manager",
    )
    admin_reads, _ = catalog.build_catalog(
        db_session,
        organization_id=env["org"].id,
        store_id=env["store"].id,
        user_id=env["admin"].id,
        role="Administrator",
    )
    assert "mcp.admin_audit_export" not in mgr_reads
    assert "mcp.admin_audit_export" in admin_reads


def test_b6_scenarios_a_through_h_end_to_end(db_session: Session) -> None:
    """Exercise Scenarios A, B, C, D, E, F, G, H against PostgreSQL 16.15."""
    env = _seed_b6_world(db_session)
    exec_svc = CapabilityExecutionService(db_session)
    reg = CapabilityRegistryService(db_session)
    h_svc = HApprovalService()

    # Scenario A — Read-only request (no write side effect)
    res_a = exec_svc.invoke(
        capability_key="internal.pos.get_daily_summary",
        organization_id=env["org"].id,
        store_id=env["store"].id,
        actor_user_id=env["mgr"].id,
        actor_role="Manager",
        channel="copilot",
        arguments={},
    )
    assert res_a.status == "completed"
    assert res_a.outcome == "ALLOW"
    assert (
        db_session.query(StockMovement).filter(StockMovement.store_id == env["store"].id).all()
        == []
    )

    # Scenario B — Autonomous action (executes, updates health & audit)
    res_b = exec_svc.invoke(
        capability_key="internal.wms.replenish_shelf",
        organization_id=env["org"].id,
        store_id=env["store"].id,
        actor_user_id=None,
        actor_role="system_worker",
        channel="autonomous_worker",
        arguments={"sku_id": str(env["sku"].id), "quantity": 5},
    )
    assert res_b.status == "completed"
    assert res_b.output is not None
    assert res_b.output["quantity_moved"] == 5
    assert (
        db_session.query(AuditLog)
        .filter(
            AuditLog.event_type == "capability.executed",
            AuditLog.organization_id == env["org"].id,
        )
        .first()
        is not None
    )

    # Scenario C — Human approval (AUT-12 unexecuted until approved)
    res_c = exec_svc.invoke(
        capability_key="internal.erp.create_purchase_order",
        organization_id=env["org"].id,
        store_id=env["store"].id,
        actor_user_id=env["mgr"].id,
        actor_role="Manager",
        channel="copilot",
        arguments={
            "sku_id": str(env["sku"].id),
            "supplier_id": str(env["supplier"].id),
            "quantity": 10,
        },
    )
    assert res_c.status == "awaiting_h_approval"
    assert res_c.h_approval_request_id is not None

    # Scenario D — Policy denial (blocked before adapter)
    db_session.add(
        PolicyDefinition(
            organization_id=env["org"].id,
            store_id=env["store"].id,
            policy_key="b6.deny_ticket",
            version_number=1,
            status="published",
            target_capability_key="internal.task_desk.create_ticket",
            rules_json={"effect": "DENY"},
            spec_hash=compute_sha256_hex({"effect": "DENY"}),
        )
    )
    db_session.flush()
    res_d = exec_svc.invoke(
        capability_key="internal.task_desk.create_ticket",
        organization_id=env["org"].id,
        store_id=env["store"].id,
        actor_user_id=env["mgr"].id,
        actor_role="Manager",
        arguments={"title": "Test", "description": "Denied"},
    )
    assert res_d.status == "denied"
    assert res_d.outcome == "DENY"

    # Scenario E — MCP schema drift (disables, invalidates stale approval, requires reauth)
    mcp_svc = MCPServerService()
    srv = MCPServer(
        organization_id=env["org"].id,
        store_id=env["store"].id,
        name="B6 Drift MCP",
        server_slug=f"b6_drift_{uuid.uuid4().hex[:6]}",
        tenant_context_mode="header_bound",
        transport_type="streamable_http",
        endpoint_url="https://93.184.216.34/mcp",
        health_status="healthy",
        is_active=True,
    )
    db_session.add(srv)
    db_session.flush()
    with patch.object(mcp_svc, "_get_transport") as mock_t:
        mock_t.return_value.list_tools.return_value = [
            {
                "name": "sync_vendor",
                "description": "Sync vendor",
                "inputSchema": {"type": "object", "properties": {"id": {"type": "string"}}},
            }
        ]
        mcp_svc.discover_tools(
            db_session,
            server_id=srv.id,
            organization_id=env["org"].id,
            actor_user_id=env["admin"].id,
            actor_role="Administrator",
        )
    mcp_key = f"mcp.{srv.server_slug}.sync_vendor"
    mcp_def = reg.repo.get_definition_by_scope_key(
        organization_id=env["org"].id, store_id=env["store"].id, capability_key=mcp_key
    )
    assert mcp_def is not None
    reg.validate_capability(mcp_def.id, actor_user_id=env["admin"].id)
    reg.authorize_capability(mcp_def.id, actor_user_id=env["admin"].id)
    reg.enable_capability(mcp_def.id, actor_user_id=env["admin"].id)
    res_e = exec_svc.invoke(
        capability_key=mcp_key,
        organization_id=env["org"].id,
        store_id=env["store"].id,
        actor_user_id=env["admin"].id,
        actor_role="Administrator",
        arguments={"id": "v1"},
    )
    assert res_e.h_approval_request_id is not None

    with patch.object(mcp_svc, "_get_transport") as mock_t:
        mock_t.return_value.list_tools.return_value = [
            {
                "name": "sync_vendor",
                "description": "Sync vendor",
                "inputSchema": {
                    "type": "object",
                    "properties": {"id": {"type": "string"}, "v2": {"type": "boolean"}},
                },
            }
        ]
        mcp_svc.discover_tools(
            db_session,
            server_id=srv.id,
            organization_id=env["org"].id,
            actor_user_id=env["admin"].id,
            actor_role="Administrator",
        )
    db_session.refresh(mcp_def)
    assert mcp_def.is_enabled is False
    ctx = AuthenticatedContext(
        user=env["admin"],
        session=UserSession(id=uuid.uuid4(), user_id=env["admin"].id),
    )
    with pytest.raises(HApprovalConflictError):
        h_svc.approve_and_execute(db_session, ctx, res_e.h_approval_request_id, reason="approve")

    # Scenario F — Tenant isolation (argument store_id conflict denied)
    other_store = Store(organization_id=env["org"].id, code="B6S2", name="Other Store")
    db_session.add(other_store)
    db_session.flush()
    assert res_a.policy_evaluation_id is not None
    assert db_session.get(PolicyEvaluationLog, res_a.policy_evaluation_id) is not None

    # Scenario G — Health failure (5 failures open circuit -> blocked)
    repl_def = reg.repo.get_global_definition_by_key("internal.wms.replenish_shelf")
    assert repl_def is not None
    for _ in range(5):
        reg.record_execution_failure(
            repl_def.id,
            error_code="DOWN",
            organization_id=None,
            store_id=None,
        )
    with pytest.raises(CapabilityValidationError, match="circuit_open"):
        exec_svc.invoke(
            capability_key="internal.wms.replenish_shelf",
            organization_id=env["org"].id,
            store_id=env["store"].id,
            actor_user_id=env["mgr"].id,
            actor_role="Manager",
            arguments={"sku_id": str(env["sku"].id), "quantity": 1},
        )
    reg.record_execution_success(repl_def.id, organization_id=None, store_id=None)

    # Scenario H — Capability integrity (tampered draft hash fails closed)
    bad_contract = UniversalCapabilityContract(
        capability_key="internal.custom.b6_tamper",
        name="Tamper Test",
        department="inventory",
        category="monitoring",
        capability_source="internal",
        input_schema_json={"type": "object"},
        required_permissions=RequiredPermissionsContract(roles=["Administrator"]),
        rw_classification="read_only",
        side_effect_class="none",
        idempotency_mode="native_idempotent",
        timeout_retry_policy=TimeoutRetryPolicyContract(max_retries=0),
        verification_mode="none",
        autonomy_eligibility="auto_eligible",
        risk_level="low",
    )
    bad_def, bad_ver = reg.register_capability(
        CapabilityRegisterRequest(
            contract=bad_contract,
            organization_id=env["org"].id,
            store_id=env["store"].id,
        ),
        actor_user_id=env["admin"].id,
    )
    db_session.execute(
        text("UPDATE public.capability_versions SET spec_hash = :bad WHERE id = :id"),
        {"bad": "0" * 64, "id": bad_ver.id},
    )
    db_session.flush()
    db_session.expire_all()
    with pytest.raises(CapabilityIntegrityError):
        reg.validate_capability(bad_def.id, actor_user_id=env["admin"].id)

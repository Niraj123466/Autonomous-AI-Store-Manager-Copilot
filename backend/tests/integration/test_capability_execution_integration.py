"""PostgreSQL integration tests for Milestone B.4 CapabilityExecutionService & HApproval."""

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from unittest.mock import patch

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.adapters.exceptions import CopilotForbiddenError, HApprovalConflictError
from app.core.deps import AuthenticatedContext
from app.models.erp import PurchaseOrder, Supplier
from app.models.h_approval_request import HApprovalRequest
from app.models.organization import Organization
from app.models.policy import PolicyDefinition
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
from app.services.capability_execution_service import CapabilityExecutionService
from app.services.capability_registry_service import (
    CapabilityIntegrityError,
    CapabilityRegistryService,
    CapabilityValidationError,
)
from app.services.h_approval_service import HApprovalService


def _seed_store_world(db: Session) -> dict[str, Any]:
    org = Organization(code=f"B4-{uuid.uuid4().hex[:6]}", name="B4 Org")
    db.add(org)
    db.flush()
    store = Store(organization_id=org.id, code="B4S1", name="B4 Store 1", timezone="UTC")
    db.add(store)
    db.flush()
    admin = User(
        organization_id=org.id,
        store_id=None,
        email=f"b4-admin-{uuid.uuid4().hex[:6]}@example.com",
        password_hash="hash",
        full_name="B4 Admin",
        role="Administrator",
        is_active=True,
    )
    mgr = User(
        organization_id=org.id,
        store_id=store.id,
        email=f"b4-mgr-{uuid.uuid4().hex[:6]}@example.com",
        password_hash="hash",
        full_name="B4 Manager",
        role="Manager",
        is_active=True,
    )
    db.add_all([admin, mgr])
    db.flush()

    wh_back = Warehouse(
        store_id=store.id,
        code=f"WH-B-{uuid.uuid4().hex[:4]}",
        name="Backroom",
        warehouse_type="backroom",
    )
    wh_shelf = Warehouse(
        store_id=store.id,
        code=f"WH-S-{uuid.uuid4().hex[:4]}",
        name="Sales Floor",
        warehouse_type="sales_floor",
    )
    db.add_all([wh_back, wh_shelf])
    db.flush()

    sku = SKU(
        store_id=store.id,
        sku_code=f"SKU-{uuid.uuid4().hex[:6]}",
        name="B4 Espresso",
        category="beverages",
        unit_price=Decimal("10.00"),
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
                backroom_quantity=50,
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
        name="Bean Co",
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
            unit_cost=Decimal("5.00"),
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


def test_capability_execution_allow_and_constraints_enforcement(db_session: Session) -> None:
    env = _seed_store_world(db_session)
    exec_svc = CapabilityExecutionService(db_session)

    # 1. Read-only ALLOW
    res_read = exec_svc.invoke(
        capability_key="internal.wms.list_inventory",
        organization_id=env["org"].id,
        store_id=env["store"].id,
        actor_user_id=env["mgr"].id,
        actor_role="Manager",
        channel="api",
        arguments={"sku_id": str(env["sku"].id)},
    )
    assert res_read.status == "completed"
    assert res_read.outcome == "ALLOW"
    assert res_read.output is not None
    assert len(res_read.output["items"]) == 2

    # 2. Copilot write -> ALLOW_WITH_CONSTRAINTS (pending_confirmation until confirmed)
    res_unconfirmed = exec_svc.invoke(
        capability_key="internal.wms.replenish_shelf",
        organization_id=env["org"].id,
        store_id=env["store"].id,
        actor_user_id=env["mgr"].id,
        actor_role="Manager",
        channel="copilot",
        arguments={"sku_id": str(env["sku"].id), "quantity": 5},
        confirmed_by_user=False,
    )
    assert res_unconfirmed.status == "pending_confirmation"
    assert res_unconfirmed.outcome == "ALLOW_WITH_CONSTRAINTS"
    assert (
        db_session.query(StockMovement).filter(StockMovement.store_id == env["store"].id).all()
        == []
    )

    # 3. Confirmed -> executes and persists StockMovement
    res_confirmed = exec_svc.invoke(
        capability_key="internal.wms.replenish_shelf",
        organization_id=env["org"].id,
        store_id=env["store"].id,
        actor_user_id=env["mgr"].id,
        actor_role="Manager",
        channel="copilot",
        arguments={"sku_id": str(env["sku"].id), "quantity": 5},
        confirmed_by_user=True,
    )
    assert res_confirmed.status == "completed"
    assert res_confirmed.output is not None
    assert res_confirmed.output["quantity_moved"] == 5

    # 4. max_quantity_cap constraint violation -> DENY before execution
    pol = PolicyDefinition(
        organization_id=env["org"].id,
        store_id=env["store"].id,
        policy_key="cap.qty_limit",
        version_number=1,
        status="published",
        target_capability_key="internal.wms.replenish_shelf",
        rules_json={"constraints": {"max_quantity_cap": 3}},
        spec_hash=compute_sha256_hex({"constraints": {"max_quantity_cap": 3}}),
    )
    db_session.add(pol)
    db_session.flush()

    res_cap = exec_svc.invoke(
        capability_key="internal.wms.replenish_shelf",
        organization_id=env["org"].id,
        store_id=env["store"].id,
        actor_user_id=env["mgr"].id,
        actor_role="Manager",
        channel="autonomous_worker",
        arguments={"sku_id": str(env["sku"].id), "quantity": 8},
    )
    assert res_cap.status == "denied"
    assert res_cap.reason_code == "CONSTRAINT_VIOLATION"


def test_capability_execution_deny_and_require_approval(db_session: Session) -> None:
    env = _seed_store_world(db_session)
    exec_svc = CapabilityExecutionService(db_session)

    # 1. DENY via explicit policy -> never invokes underlying adapter
    deny_pol = PolicyDefinition(
        organization_id=env["org"].id,
        store_id=env["store"].id,
        policy_key="deny.replenish",
        version_number=1,
        status="published",
        target_capability_key="internal.wms.replenish_shelf",
        rules_json={"effect": "DENY"},
        spec_hash=compute_sha256_hex({"effect": "DENY"}),
    )
    db_session.add(deny_pol)
    db_session.flush()

    with patch.object(exec_svc, "_execute_internal") as mock_exec:
        res_deny = exec_svc.invoke(
            capability_key="internal.wms.replenish_shelf",
            organization_id=env["org"].id,
            store_id=env["store"].id,
            actor_user_id=env["mgr"].id,
            actor_role="Manager",
            channel="api",
            arguments={"sku_id": str(env["sku"].id), "quantity": 5},
        )
    mock_exec.assert_not_called()
    assert res_deny.status == "denied"
    assert res_deny.outcome == "DENY"

    # 2. REQUIRE_APPROVAL (AUT-12) -> creates bound HApprovalRequest, does not execute
    with patch.object(exec_svc, "_execute_internal") as mock_exec:
        res_req = exec_svc.invoke(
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
    mock_exec.assert_not_called()
    assert res_req.status == "awaiting_h_approval"
    assert res_req.outcome == "REQUIRE_APPROVAL"
    assert res_req.h_approval_request_id is not None

    approval = db_session.get(HApprovalRequest, res_req.h_approval_request_id)
    assert approval is not None
    assert approval.capability_definition_id == res_req.capability_definition_id
    assert approval.capability_version_id == res_req.capability_version_id
    assert approval.policy_evaluation_id == res_req.policy_evaluation_id
    assert approval.canonical_arguments_hash is not None


def test_unpublished_and_tampered_capability_blocked(db_session: Session) -> None:
    env = _seed_store_world(db_session)
    reg = CapabilityRegistryService(db_session)
    exec_svc = CapabilityExecutionService(db_session)

    contract = UniversalCapabilityContract(
        capability_key="internal.custom.b4_unpub",
        name="Unpublished Test",
        department="inventory",
        category="monitoring",
        capability_source="internal",
        input_schema_json={"type": "object"},
        required_permissions=RequiredPermissionsContract(roles=["Administrator", "Manager"]),
        rw_classification="read_only",
        side_effect_class="none",
        idempotency_mode="native_idempotent",
        timeout_retry_policy=TimeoutRetryPolicyContract(max_retries=0),
        verification_mode="none",
        autonomy_eligibility="auto_eligible",
        risk_level="low",
    )
    defn, ver = reg.register_capability(
        CapabilityRegisterRequest(
            contract=contract,
            organization_id=env["org"].id,
            store_id=env["store"].id,
        ),
        actor_user_id=env["admin"].id,
    )

    with pytest.raises(CapabilityValidationError, match="not enabled"):
        exec_svc.invoke(
            capability_key="internal.custom.b4_unpub",
            organization_id=env["org"].id,
            store_id=env["store"].id,
            actor_user_id=env["admin"].id,
            actor_role="Administrator",
        )

    # Tamper with draft schema_hash in DB -> cannot validate or authorize
    db_session.execute(
        text("UPDATE public.capability_versions SET schema_hash = :bad WHERE id = :id"),
        {"bad": "f" * 64, "id": ver.id},
    )
    db_session.flush()
    db_session.expire_all()

    with pytest.raises(CapabilityIntegrityError):
        reg.validate_capability(defn.id, actor_user_id=env["admin"].id)


def test_h_approval_binding_invalidation_on_args_disable_and_policy(db_session: Session) -> None:
    env = _seed_store_world(db_session)
    exec_svc = CapabilityExecutionService(db_session)
    h_svc = HApprovalService()
    reg = CapabilityRegistryService(db_session)

    # Register & enable a custom H-approval capability for clean isolation
    contract = UniversalCapabilityContract(
        capability_key="internal.custom.b4_bound_h",
        name="Bound H Op",
        department="inventory",
        category="replenishment",
        capability_source="internal",
        input_schema_json={"type": "object", "properties": {"quantity": {"type": "integer"}}},
        required_permissions=RequiredPermissionsContract(roles=["Administrator", "Manager"]),
        rw_classification="write",
        side_effect_class="internal_reversible",
        idempotency_mode="required_key",
        timeout_retry_policy=TimeoutRetryPolicyContract(max_retries=0),
        verification_mode="none",
        autonomy_eligibility="h_approval_required",
        risk_level="high",
    )
    defn, _ = reg.register_capability(
        CapabilityRegisterRequest(
            contract=contract,
            organization_id=env["org"].id,
            store_id=env["store"].id,
        ),
        actor_user_id=env["admin"].id,
    )
    reg.validate_capability(defn.id, actor_user_id=env["admin"].id)
    reg.authorize_capability(defn.id, actor_user_id=env["admin"].id)
    reg.enable_capability(defn.id, actor_user_id=env["admin"].id)

    ctx = AuthenticatedContext(
        user=env["admin"],
        session=UserSession(
            id=uuid.uuid4(),
            user_id=env["admin"].id,
        ),
    )

    # Case A: Mutated payload_json -> canonical_arguments_hash mismatch -> invalidated
    res_a = exec_svc.invoke(
        capability_key="internal.custom.b4_bound_h",
        organization_id=env["org"].id,
        store_id=env["store"].id,
        actor_user_id=env["mgr"].id,
        actor_role="Manager",
        arguments={"quantity": 10},
    )
    assert res_a.h_approval_request_id is not None
    app_a = db_session.get(HApprovalRequest, res_a.h_approval_request_id)
    assert app_a is not None
    app_a.payload_json = {"quantity": 999}
    db_session.flush()

    with pytest.raises(HApprovalConflictError, match="bound arguments have changed"):
        h_svc.approve_and_execute(db_session, ctx, app_a.id, reason="approve")
    assert app_a.approval_status == "invalidated"

    # Case B: Capability disabled before approval -> invalidated
    res_b = exec_svc.invoke(
        capability_key="internal.custom.b4_bound_h",
        organization_id=env["org"].id,
        store_id=env["store"].id,
        actor_user_id=env["mgr"].id,
        actor_role="Manager",
        arguments={"quantity": 10},
    )
    assert res_b.h_approval_request_id is not None
    reg.disable_capability(defn.id, actor_user_id=env["admin"].id)

    with pytest.raises(HApprovalConflictError, match="no longer executable"):
        h_svc.approve_and_execute(db_session, ctx, res_b.h_approval_request_id, reason="approve")
    app_b = db_session.get(HApprovalRequest, res_b.h_approval_request_id)
    assert app_b is not None
    assert app_b.approval_status == "invalidated"

    # Case C: Re-enable capability, but tighten policy to DENY -> invalidated on re-evaluation
    reg.enable_capability(defn.id, actor_user_id=env["admin"].id)
    res_c = exec_svc.invoke(
        capability_key="internal.custom.b4_bound_h",
        organization_id=env["org"].id,
        store_id=env["store"].id,
        actor_user_id=env["mgr"].id,
        actor_role="Manager",
        arguments={"quantity": 10},
    )
    assert res_c.h_approval_request_id is not None
    db_session.add(
        PolicyDefinition(
            organization_id=env["org"].id,
            store_id=env["store"].id,
            policy_key="block.bound_h",
            version_number=1,
            status="published",
            target_capability_key="internal.custom.b4_bound_h",
            rules_json={"effect": "DENY"},
            spec_hash=compute_sha256_hex({"effect": "DENY"}),
        )
    )
    db_session.flush()

    with pytest.raises(CopilotForbiddenError, match="policy re-evaluation"):
        h_svc.approve_and_execute(db_session, ctx, res_c.h_approval_request_id, reason="approve")
    app_c = db_session.get(HApprovalRequest, res_c.h_approval_request_id)
    assert app_c is not None
    assert app_c.approval_status == "invalidated"


def test_cross_tenant_argument_conflict_denied(db_session: Session) -> None:
    env = _seed_store_world(db_session)
    exec_svc = CapabilityExecutionService(db_session)

    # Register capability allowing extra store_id property to test PolicyEngine conflict check
    reg = CapabilityRegistryService(db_session)
    contract = UniversalCapabilityContract(
        capability_key="internal.custom.b4_cross_tenant",
        name="Cross Tenant Check",
        department="inventory",
        category="monitoring",
        capability_source="internal",
        input_schema_json={
            "type": "object",
            "properties": {"store_id": {"type": "string"}},
        },
        required_permissions=RequiredPermissionsContract(roles=["Administrator", "Manager"]),
        rw_classification="read_only",
        side_effect_class="none",
        idempotency_mode="native_idempotent",
        timeout_retry_policy=TimeoutRetryPolicyContract(max_retries=0),
        verification_mode="none",
        autonomy_eligibility="auto_eligible",
        risk_level="low",
    )
    defn, _ = reg.register_capability(
        CapabilityRegisterRequest(
            contract=contract,
            organization_id=env["org"].id,
            store_id=env["store"].id,
        ),
        actor_user_id=env["admin"].id,
    )
    reg.validate_capability(defn.id, actor_user_id=env["admin"].id)
    reg.authorize_capability(defn.id, actor_user_id=env["admin"].id)
    reg.enable_capability(defn.id, actor_user_id=env["admin"].id)

    res = exec_svc.invoke(
        capability_key="internal.custom.b4_cross_tenant",
        organization_id=env["org"].id,
        store_id=env["store"].id,
        actor_user_id=env["mgr"].id,
        actor_role="Manager",
        arguments={"store_id": str(uuid.uuid4())},
    )
    assert res.status == "denied"
    assert res.reason_code == "MCP_CONTEXT_CONFLICT"

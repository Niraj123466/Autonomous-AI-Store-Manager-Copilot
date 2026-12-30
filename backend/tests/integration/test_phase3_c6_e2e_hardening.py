"""Phase 3 C.6 E2E validation of the 4 reference workflows and security hardening."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.deps import AuthenticatedContext
from app.core.security import create_access_token, hash_password
from app.models.activity import ActivityDefinition
from app.models.erp import PurchaseOrder, Supplier
from app.models.h_approval_request import HApprovalRequest
from app.models.organization import Organization
from app.models.session import UserSession
from app.models.simulation import SimulatedClock
from app.models.sku import SKU
from app.models.store import Store
from app.models.user import User
from app.models.warehouse import Warehouse
from app.models.wms import InventoryBalance
from app.models.workflow import WorkflowExecution
from app.services.autonomous_worker_service import AutonomousWorkerService
from app.services.h_approval_service import HApprovalService
from app.services.workflow_validator import WorkflowValidator


def _seed_c6_world(db: Session) -> dict[str, Any]:
    org = Organization(code=f"C6-{uuid.uuid4().hex[:6]}", name="C6 Retail Org")
    db.add(org)
    db.flush()

    s1 = Store(organization_id=org.id, code="S1", name="Store One", timezone="UTC")
    s2 = Store(organization_id=org.id, code="S2", name="Store Two", timezone="UTC")
    db.add_all([s1, s2])
    db.flush()

    now_utc = datetime.now(UTC)
    db.add(SimulatedClock(store_id=s1.id, current_sim_time=now_utc))

    admin = User(
        organization_id=org.id,
        store_id=s1.id,
        email=f"admin-c6-{uuid.uuid4().hex[:6]}@example.com",
        password_hash=hash_password("Pass123!"),
        full_name="C6 Admin",
        role="Administrator",
        is_active=True,
    )
    mgr = User(
        organization_id=org.id,
        store_id=s1.id,
        email=f"mgr-c6-{uuid.uuid4().hex[:6]}@example.com",
        password_hash=hash_password("Pass123!"),
        full_name="C6 Manager",
        role="Manager",
        is_active=True,
    )
    db.add_all([admin, mgr])
    db.flush()

    sess_admin = UserSession(user_id=admin.id, expires_at=now_utc + timedelta(hours=2))
    sess = UserSession(user_id=mgr.id, expires_at=now_utc + timedelta(hours=2))
    db.add_all([sess_admin, sess])
    db.flush()

    wh_back = Warehouse(
        store_id=s1.id, code="BACKROOM", name="Backroom", warehouse_type="backroom"
    )
    wh_shelf = Warehouse(
        store_id=s1.id, code="SHELF", name="Shelf", warehouse_type="sales_floor"
    )
    sku = SKU(
        store_id=s1.id,
        sku_code=f"MILK-{uuid.uuid4().hex[:6]}",
        name="Whole Milk",
        category="dairy",
        unit_price=4.00,
        reorder_level=10,
    )
    supplier = Supplier(
        store_id=s1.id,
        supplier_code=f"SUP-{uuid.uuid4().hex[:6]}",
        name="Dairy Direct",
        lead_time_days=2,
    )
    db.add_all([wh_back, wh_shelf, sku, supplier])
    db.flush()

    db.add_all(
        [
            InventoryBalance(
                store_id=s1.id,
                warehouse_id=wh_back.id,
                sku_id=sku.id,
                backroom_quantity=25,
                shelf_quantity=0,
                updated_at=now_utc,
            ),
            InventoryBalance(
                store_id=s1.id,
                warehouse_id=wh_shelf.id,
                sku_id=sku.id,
                backroom_quantity=0,
                shelf_quantity=2,
                updated_at=now_utc,
            ),
        ]
    )

    act = ActivityDefinition(
        organization_id=org.id,
        store_id=s1.id,
        activity_code=f"c6-act-{uuid.uuid4().hex[:6]}",
        name="C6 Activity",
        department="inventory",
        activity_kind="autonomous",
        creation_source="api",
        status="published",
    )
    db.add(act)
    db.flush()

    admin_token = create_access_token(
        user_id=admin.id,
        session_id=sess_admin.id,
        organization_id=org.id,
        store_id=s1.id,
        role="Administrator",
    )
    token = create_access_token(
        user_id=mgr.id,
        session_id=sess.id,
        organization_id=org.id,
        store_id=s1.id,
        role="Manager",
    )
    db.commit()

    return {
        "org": org,
        "s1": s1,
        "s2": s2,
        "admin": admin,
        "mgr": mgr,
        "sess_admin": sess_admin,
        "sess": sess,
        "sku": sku,
        "supplier": supplier,
        "wh_shelf": wh_shelf,
        "act": act,
        "hdr_admin": {"Authorization": f"Bearer {admin_token}"},
        "hdr": {"Authorization": f"Bearer {token}"},
    }


def test_c6_reference_workflows_e2e_and_safe_failure(
    client: TestClient, db_session: Session
) -> None:
    env = _seed_c6_world(db_session)
    worker = AutonomousWorkerService(worker_id="c6-e2e-worker")
    mgr_ctx = AuthenticatedContext(user=env["mgr"], session=env["sess"])

    # --- Reference Workflow 1: Low-Stock Replenishment ---
    wf1_steps = [
        {
            "step_key": "scan_inventory",
            "step_type": "capability",
            "capability_key": "internal.wms.list_inventory",
            "depends_on": [],
            "input_mapping": {"sku_id": "$.input.sku_id"},
        },
        {
            "step_key": "create_restock_ticket",
            "step_type": "capability",
            "capability_key": "internal.task_desk.create_ticket",
            "depends_on": ["scan_inventory"],
            "input_mapping": {
                "title": "Restock Whole Milk",
                "description": "Low stock detected on sales floor.",
                "priority": "high",
            },
        },
        {
            "step_key": "replenish_shelf",
            "step_type": "capability",
            "capability_key": "internal.wms.replenish_shelf",
            "depends_on": ["create_restock_ticket"],
            "input_mapping": {"sku_id": "$.input.sku_id", "quantity": 5},
        },
    ]
    r1 = client.post(
        "/api/v1/workflows",
        json={
            "workflow_key": "wf_ref1_low_stock",
            "store_id": str(env["s1"].id),
            "steps_spec_json": wf1_steps,
        },
        headers=env["hdr_admin"],
    )
    assert r1.status_code == 201
    wf1_id = r1.json()["id"]
    assert (
        client.post(f"/api/v1/workflows/{wf1_id}/publish", headers=env["hdr_admin"]).status_code
        == 200
    )

    run1 = client.post(
        f"/api/v1/workflows/{wf1_id}/run",
        json={
            "store_id": str(env["s1"].id),
            "input_context_json": {"sku_id": str(env["sku"].id)},
        },
        headers=env["hdr_admin"],
    )
    assert run1.status_code == 201
    exe1_id = uuid.UUID(run1.json()["execution"]["id"])

    for _ in range(3):
        step = worker.run_workflow_step_once(db_session)
        assert step is not None and step.status == "completed"

    db_session.expire_all()
    assert db_session.get(WorkflowExecution, exe1_id).status == "completed"  # type: ignore[union-attr]
    total_shelf = sum(
        b.shelf_quantity
        for b in db_session.query(InventoryBalance)
        .filter_by(store_id=env["s1"].id, sku_id=env["sku"].id)
        .all()
    )
    assert total_shelf == 7

    # --- Reference Workflow 2: Expiry Monitoring (unseeded capability fails safely) ---
    wf2_steps = [
        {
            "step_key": "check_expiring",
            "step_type": "capability",
            "capability_key": "internal.wms.list_expiring_batches",
            "depends_on": [],
            "input_mapping": {"days_until_expiry": 3},
        }
    ]
    r2 = client.post(
        "/api/v1/workflows",
        json={
            "workflow_key": "wf_ref2_expiry",
            "store_id": str(env["s1"].id),
            "steps_spec_json": wf2_steps,
        },
        headers=env["hdr_admin"],
    )
    assert r2.status_code == 201
    wf2_id = r2.json()["id"]
    v2 = client.post(f"/api/v1/workflows/{wf2_id}/validate", headers=env["hdr_admin"])
    assert v2.status_code == 200 and v2.json()["is_valid"] is False
    assert (
        client.post(f"/api/v1/workflows/{wf2_id}/publish", headers=env["hdr_admin"]).status_code
        == 422
    )

    # --- Reference Workflow 3: Human Approval + Duplicate Approval Idempotency ---
    wf3_steps = [
        {
            "step_key": "create_po",
            "step_type": "capability",
            "capability_key": "internal.erp.create_purchase_order",
            "depends_on": [],
            "input_mapping": {
                "sku_id": "$.input.sku_id",
                "supplier_id": "$.input.supplier_id",
                "quantity": 10,
            },
        }
    ]
    r3 = client.post(
        "/api/v1/workflows",
        json={
            "workflow_key": "wf_ref3_approval",
            "store_id": str(env["s1"].id),
            "steps_spec_json": wf3_steps,
        },
        headers=env["hdr_admin"],
    )
    assert r3.status_code == 201
    wf3_id = r3.json()["id"]
    assert (
        client.post(f"/api/v1/workflows/{wf3_id}/publish", headers=env["hdr_admin"]).status_code
        == 200
    )
    run3 = client.post(
        f"/api/v1/workflows/{wf3_id}/run",
        json={
            "store_id": str(env["s1"].id),
            "input_context_json": {
                "sku_id": str(env["sku"].id),
                "supplier_id": str(env["supplier"].id),
            },
        },
        headers=env["hdr_admin"],
    )
    assert run3.status_code == 201
    exe3_id = uuid.UUID(run3.json()["execution"]["id"])

    s3 = worker.run_workflow_step_once(db_session)
    assert s3 is not None and s3.status == "awaiting_approval"
    ha_id = s3.h_approval_request_id
    assert ha_id is not None

    ha_svc = HApprovalService()
    app1, inline1 = ha_svc.approve_and_execute(db_session, mgr_ctx, ha_id, reason="Approved")
    app2, inline2 = ha_svc.approve_and_execute(db_session, mgr_ctx, ha_id, reason="Duplicate")
    assert app1.approval_status == "approved" and inline1 is False
    assert app2.approval_status == "approved" and inline2 is False

    s3_done = worker.run_workflow_step_once(db_session)
    assert s3_done is not None and s3_done.status == "completed"
    db_session.expire_all()
    assert db_session.get(WorkflowExecution, exe3_id).status == "completed"  # type: ignore[union-attr]
    assert db_session.get(HApprovalRequest, ha_id).execution_status == "completed"  # type: ignore[union-attr]
    assert db_session.query(PurchaseOrder).filter_by(store_id=env["s1"].id).count() == 1

    # --- Reference Workflow 4: Conditional Branching ---
    wf4_steps = [
        {
            "step_key": "check_stock",
            "step_type": "capability",
            "capability_key": "internal.wms.list_inventory",
            "depends_on": [],
            "input_mapping": {"sku_id": "$.input.sku_id"},
        },
        {
            "step_key": "branch_skip",
            "step_type": "condition",
            "depends_on": ["check_stock"],
            "when": "input['prefer_transfer'] == True",
            "condition": "1 == 1",
        },
        {
            "step_key": "branch_po",
            "step_type": "condition",
            "depends_on": ["check_stock"],
            "when": "input['prefer_transfer'] == False",
            "condition": "1 == 1",
        },
        {
            "step_key": "finish",
            "step_type": "condition",
            "depends_on": ["branch_skip", "branch_po"],
            "join_mode": "any_completed",
            "condition": "1 == 1",
        },
    ]
    r4 = client.post(
        "/api/v1/workflows",
        json={
            "workflow_key": "wf_ref4_branch",
            "store_id": str(env["s1"].id),
            "steps_spec_json": wf4_steps,
        },
        headers=env["hdr_admin"],
    )
    assert r4.status_code == 201
    wf4_id = r4.json()["id"]
    assert (
        client.post(f"/api/v1/workflows/{wf4_id}/publish", headers=env["hdr_admin"]).status_code
        == 200
    )
    run4 = client.post(
        f"/api/v1/workflows/{wf4_id}/run",
        json={
            "store_id": str(env["s1"].id),
            "input_context_json": {"sku_id": str(env["sku"].id), "prefer_transfer": False},
        },
        headers=env["hdr_admin"],
    )
    assert run4.status_code == 201
    exe4_id = uuid.UUID(run4.json()["execution"]["id"])

    for _ in range(3):
        st = worker.run_workflow_step_once(db_session)
        assert st is not None
    db_session.expire_all()
    assert db_session.get(WorkflowExecution, exe4_id).status == "completed"  # type: ignore[union-attr]


def test_c6_security_hardening_cross_store_and_malicious_expressions(
    client: TestClient, db_session: Session
) -> None:
    env = _seed_c6_world(db_session)
    other_store = str(env["s2"].id)

    # Manager cannot pass another store_id to capabilities, draft creation, or triggers
    assert (
        client.get(
            f"/api/v1/workflows/capabilities?store_id={other_store}", headers=env["hdr"]
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/v1/workflows",
            json={
                "workflow_key": "cross_store_wf",
                "store_id": other_store,
                "steps_spec_json": [
                    {
                        "step_key": "c1",
                        "step_type": "condition",
                        "depends_on": [],
                        "condition": "1 == 1",
                    }
                ],
            },
            headers=env["hdr"],
        ).status_code
        == 403
    )

    # Malicious expression rejected by WorkflowValidator
    res = WorkflowValidator(db_session).validate(
        [
            {
                "step_key": "evil",
                "step_type": "condition",
                "depends_on": [],
                "condition": "__import__('os').system('id')",
            }
        ],
        organization_id=env["org"].id,
        store_id=env["s1"].id,
    )
    assert res.is_valid is False
    assert any("Forbidden" in e or "invalid" in e.lower() for e in res.errors)

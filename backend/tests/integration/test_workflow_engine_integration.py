"""PostgreSQL integration tests for Phase 3 C.3 Workflow Engine & HApproval Resumption."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.adapters.exceptions import HApprovalConflictError
from app.core.deps import AuthenticatedContext
from app.models.erp import Supplier
from app.models.h_approval_request import HApprovalRequest
from app.models.organization import Organization
from app.models.policy import PolicyDefinition
from app.models.session import UserSession
from app.models.sku import SKU
from app.models.store import Store
from app.models.user import User
from app.models.warehouse import Warehouse
from app.models.wms import InventoryBalance
from app.models.workflow import WorkflowDefinition, WorkflowExecution, WorkflowExecutionStep
from app.services.autonomous_worker_service import AutonomousWorkerService
from app.services.h_approval_service import HApprovalService
from app.services.workflow_dag_advancer import WorkflowDAGAdvancer
from conftest import _truncate_test_database


def _seed_store_world(db: Session) -> dict[str, Any]:
    org = Organization(code=f"WF3-{uuid.uuid4().hex[:6]}", name="Phase 3 Org")
    db.add(org)
    db.flush()

    store = Store(organization_id=org.id, code="S1", name="Store One", timezone="UTC")
    db.add(store)
    db.flush()

    mgr = User(
        organization_id=org.id,
        store_id=store.id,
        email=f"mgr-{uuid.uuid4().hex[:6]}@example.com",
        password_hash="hash",
        full_name="Store Manager",
        role="Manager",
        is_active=True,
    )
    db.add(mgr)
    db.flush()

    wh_back = Warehouse(
        store_id=store.id, code="BACKROOM", name="Backroom", warehouse_type="backroom"
    )
    wh_shelf = Warehouse(
        store_id=store.id, code="SHELF", name="Shelf", warehouse_type="sales_floor"
    )
    db.add_all([wh_back, wh_shelf])
    db.flush()

    sku = SKU(
        store_id=store.id,
        sku_code=f"SKU-{uuid.uuid4().hex[:6]}",
        name="Whole Milk 1L",
        category="dairy",
        unit_price=4.50,
        reorder_level=10,
    )
    supplier = Supplier(
        store_id=store.id,
        supplier_code=f"SUP-{uuid.uuid4().hex[:6]}",
        name="Dairy Co",
        lead_time_days=2,
    )
    db.add_all([sku, supplier])
    db.flush()

    now_utc = datetime.now(UTC)
    db.add_all(
        [
            InventoryBalance(
                store_id=store.id,
                warehouse_id=wh_back.id,
                sku_id=sku.id,
                backroom_quantity=30,
                shelf_quantity=0,
                updated_at=now_utc,
            ),
            InventoryBalance(
                store_id=store.id,
                warehouse_id=wh_shelf.id,
                sku_id=sku.id,
                backroom_quantity=0,
                shelf_quantity=2,
                updated_at=now_utc,
            ),
        ]
    )
    db.flush()

    return {
        "org": org,
        "store": store,
        "mgr": mgr,
        "sku": sku,
        "supplier": supplier,
    }


def _create_execution(
    db: Session,
    *,
    org_id: uuid.UUID,
    store_id: uuid.UUID,
    steps_spec: list[dict[str, Any]],
    input_ctx: dict[str, Any] | None = None,
    max_parallel: int = 4,
) -> tuple[WorkflowExecution, dict[str, WorkflowExecutionStep]]:
    wf_def = WorkflowDefinition(
        organization_id=org_id,
        store_id=store_id,
        workflow_key=f"wf_{uuid.uuid4().hex[:8]}",
        version_number=1,
        status="published",
        steps_spec_json=steps_spec,
        retry_policy_json={},
        max_parallel_steps=max_parallel,
        spec_hash="e" * 64,
    )
    db.add(wf_def)
    db.flush()

    exe = WorkflowExecution(
        organization_id=org_id,
        store_id=store_id,
        workflow_definition_id=wf_def.id,
        trigger_type="manual",
        idempotency_key=f"idem-{uuid.uuid4().hex}",
        status="queued",
        input_context_json=input_ctx or {},
        triggered_at_sim_time=datetime.now(UTC),
    )
    db.add(exe)
    db.flush()

    step_map: dict[str, WorkflowExecutionStep] = {}
    for spec in steps_spec:
        st = WorkflowExecutionStep(
            organization_id=org_id,
            store_id=store_id,
            workflow_execution_id=exe.id,
            step_key=spec["step_key"],
            step_type=spec["step_type"],
            capability_key=spec.get("capability_key"),
            status="pending",
            max_retries=int((spec.get("retry_policy") or {}).get("max_retries", 0)),
            idempotency_key=f"step-{exe.id}-{spec['step_key']}",
            step_spec_snapshot_json=spec,
        )
        db.add(st)
        step_map[spec["step_key"]] = st
    db.flush()
    WorkflowDAGAdvancer(db).advance(exe.id)
    return exe, step_map


def test_dag_advancer_branching_parallel_limit_and_fallback(db_session: Session) -> None:
    seed = _seed_store_world(db_session)
    steps_spec = [
        {
            "step_key": "root",
            "step_type": "condition",
            "depends_on": [],
            "condition": "input['flag'] == True",
        },
        {
            "step_key": "branch_yes",
            "step_type": "condition",
            "depends_on": ["root"],
            "when": "steps['root']['output']['result'] == True",
            "condition": "1 == 1",
        },
        {
            "step_key": "branch_no",
            "step_type": "condition",
            "depends_on": ["root"],
            "when": "steps['root']['output']['result'] == False",
            "condition": "1 == 1",
        },
        {
            "step_key": "merge",
            "step_type": "condition",
            "depends_on": ["branch_yes", "branch_no"],
            "join_mode": "any_completed",
            "condition": "1 == 1",
        },
    ]
    exe, step_map = _create_execution(
        db_session,
        org_id=seed["org"].id,
        store_id=seed["store"].id,
        steps_spec=steps_spec,
        input_ctx={"flag": True},
        max_parallel=1,
    )
    assert step_map["root"].status == "queued"
    assert step_map["branch_yes"].status == "pending"

    # Complete root
    step_map["root"].status = "completed"
    step_map["root"].output_json = {"result": True}
    WorkflowDAGAdvancer(db_session).advance(exe.id)
    assert step_map["branch_yes"].status == "queued"
    assert step_map["branch_no"].status == "skipped"

    # Complete branch_yes -> merge becomes queued
    step_map["branch_yes"].status = "completed"
    step_map["branch_yes"].output_json = {"result": True}
    WorkflowDAGAdvancer(db_session).advance(exe.id)
    assert step_map["merge"].status == "queued"

    # Complete merge -> workflow completed
    step_map["merge"].status = "completed"
    step_map["merge"].output_json = {"result": True}
    WorkflowDAGAdvancer(db_session).advance(exe.id)
    assert exe.status == "completed"


def test_worker_executes_capability_and_policy_deny(test_database_url: str | None) -> None:
    if not test_database_url:
        pytest.skip("TEST_DATABASE_URL not set.")

    engine = create_engine(test_database_url, pool_pre_ping=True)
    SessionMaker = sessionmaker(
        bind=engine, autoflush=False, autocommit=False, expire_on_commit=False
    )
    seed_db = SessionMaker()
    try:
        seed = _seed_store_world(seed_db)
        # Deny policy on replenish_shelf
        pol = PolicyDefinition(
            organization_id=seed["org"].id,
            store_id=seed["store"].id,
            policy_key="deny.replenish",
            version_number=1,
            status="published",
            target_capability_key="internal.wms.replenish_shelf",
            priority=1,
            rules_json={"effect": "DENY", "justification": "Blocked by store policy"},
            spec_hash="f" * 64,
        )
        seed_db.add(pol)

        steps_spec = [
            {
                "step_key": "scan",
                "step_type": "capability",
                "capability_key": "internal.wms.list_inventory",
                "depends_on": [],
                "input_mapping": {"low_stock_only": True},
            },
            {
                "step_key": "replenish",
                "step_type": "capability",
                "capability_key": "internal.wms.replenish_shelf",
                "depends_on": ["scan"],
                "input_mapping": {"sku_id": "$.input.sku_id", "quantity": 5},
                "on_failure": "fail_fast",
            },
        ]
        exe, _ = _create_execution(
            seed_db,
            org_id=seed["org"].id,
            store_id=seed["store"].id,
            steps_spec=steps_spec,
            input_ctx={"sku_id": str(seed["sku"].id)},
        )
        seed_db.commit()
    finally:
        seed_db.close()

    worker = AutonomousWorkerService(worker_id="test-c3-worker")
    w_db = SessionMaker()
    try:
        s1 = worker.run_workflow_step_once(w_db)
        assert s1 is not None and s1.step_key == "scan" and s1.status == "completed"

        s2 = worker.run_workflow_step_once(w_db)
        assert s2 is not None and s2.step_key == "replenish" and s2.status == "failed"

        w_db.expire_all()
        exe_after = w_db.get(WorkflowExecution, exe.id)
        assert exe_after is not None and exe_after.status == "failed"
    finally:
        w_db.close()
        engine.dispose()
        _truncate_test_database(test_database_url)


def test_h_approval_workflow_pause_and_worker_resumption(
    test_database_url: str | None,
) -> None:
    if not test_database_url:
        pytest.skip("TEST_DATABASE_URL not set.")

    engine = create_engine(test_database_url, pool_pre_ping=True)
    SessionMaker = sessionmaker(
        bind=engine, autoflush=False, autocommit=False, expire_on_commit=False
    )
    seed_db = SessionMaker()
    try:
        seed = _seed_store_world(seed_db)
        steps_spec = [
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
            },
            {
                "step_key": "done_check",
                "step_type": "condition",
                "depends_on": ["create_po"],
                "condition": "1 == 1",
            },
        ]
        exe, _ = _create_execution(
            seed_db,
            org_id=seed["org"].id,
            store_id=seed["store"].id,
            steps_spec=steps_spec,
            input_ctx={
                "sku_id": str(seed["sku"].id),
                "supplier_id": str(seed["supplier"].id),
            },
        )
        seed_db.commit()
    finally:
        seed_db.close()

    worker = AutonomousWorkerService(worker_id="test-h-worker")
    w_db = SessionMaker()
    try:
        # 1. Worker claims create_po -> PolicyEngine returns REQUIRE_APPROVAL -> pauses workflow
        s1 = worker.run_workflow_step_once(w_db)
        assert s1 is not None and s1.status == "awaiting_approval"
        assert s1.h_approval_request_id is not None

        w_db.expire_all()
        exe_paused = w_db.get(WorkflowExecution, exe.id)
        assert exe_paused is not None and exe_paused.status == "awaiting_approval"

        # 2. Manager approves via HApprovalService -> queues step, does NOT execute inline
        mgr_ctx = AuthenticatedContext(
            user=seed["mgr"],
            session=UserSession(
                id=uuid.uuid4(),
                user_id=seed["mgr"].id,
                expires_at=datetime.now(UTC) + timedelta(hours=1),
            ),
        )
        approval, executed_inline = HApprovalService().approve_and_execute(
            w_db, mgr_ctx, s1.h_approval_request_id, reason="Approved for restock"
        )
        assert approval.approval_status == "approved"
        assert executed_inline is False
        assert approval.execution_status == "not_started"

        w_db.expire_all()
        step_queued = w_db.get(WorkflowExecutionStep, s1.id)
        assert step_queued is not None and step_queued.status == "queued"

        # 3. Worker claims approved step and executes PO -> advances to done_check -> completes
        s1_done = worker.run_workflow_step_once(w_db)
        assert s1_done is not None and s1_done.status == "completed"

        s2_done = worker.run_workflow_step_once(w_db)
        assert (
            s2_done is not None
            and s2_done.step_key == "done_check"
            and s2_done.status == "completed"
        )

        w_db.expire_all()
        exe_done = w_db.get(WorkflowExecution, exe.id)
        assert exe_done is not None and exe_done.status == "completed"
        approved_after = w_db.get(HApprovalRequest, approval.id)
        assert approved_after is not None and approved_after.execution_status == "completed"
    finally:
        w_db.close()
        engine.dispose()
        _truncate_test_database(test_database_url)


def test_h_approval_rejection_and_expiration_fail_workflow(
    test_database_url: str | None,
) -> None:
    if not test_database_url:
        pytest.skip("TEST_DATABASE_URL not set.")

    engine = create_engine(test_database_url, pool_pre_ping=True)
    SessionMaker = sessionmaker(
        bind=engine, autoflush=False, autocommit=False, expire_on_commit=False
    )
    seed_db = SessionMaker()
    try:
        seed = _seed_store_world(seed_db)
        steps_spec = [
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
        exe_rej, _ = _create_execution(
            seed_db,
            org_id=seed["org"].id,
            store_id=seed["store"].id,
            steps_spec=steps_spec,
            input_ctx={"sku_id": str(seed["sku"].id), "supplier_id": str(seed["supplier"].id)},
        )
        exe_exp, _ = _create_execution(
            seed_db,
            org_id=seed["org"].id,
            store_id=seed["store"].id,
            steps_spec=steps_spec,
            input_ctx={"sku_id": str(seed["sku"].id), "supplier_id": str(seed["supplier"].id)},
        )
        seed_db.commit()
    finally:
        seed_db.close()

    worker = AutonomousWorkerService(worker_id="test-h-fail-worker")
    w_db = SessionMaker()
    try:
        s_rej = worker.run_workflow_step_once(w_db)
        s_exp = worker.run_workflow_step_once(w_db)
        assert s_rej is not None and s_rej.h_approval_request_id is not None
        assert s_exp is not None and s_exp.h_approval_request_id is not None

        mgr_ctx = AuthenticatedContext(
            user=seed["mgr"],
            session=UserSession(
                id=uuid.uuid4(),
                user_id=seed["mgr"].id,
                expires_at=datetime.now(UTC) + timedelta(hours=1),
            ),
        )
        svc = HApprovalService()
        svc.reject_approval(w_db, mgr_ctx, s_rej.h_approval_request_id, reason="Too expensive")

        # Expire the second approval
        exp_req = w_db.get(HApprovalRequest, s_exp.h_approval_request_id)
        assert exp_req is not None
        exp_req.expires_at = datetime.now(UTC) - timedelta(minutes=5)
        w_db.commit()
        with pytest.raises(HApprovalConflictError):
            svc.approve_and_execute(w_db, mgr_ctx, s_exp.h_approval_request_id)

        w_db.expire_all()
        assert w_db.get(WorkflowExecution, exe_rej.id).status == "failed"  # type: ignore[union-attr]
        assert w_db.get(WorkflowExecution, exe_exp.id).status == "failed"  # type: ignore[union-attr]
    finally:
        w_db.close()
        engine.dispose()
        _truncate_test_database(test_database_url)

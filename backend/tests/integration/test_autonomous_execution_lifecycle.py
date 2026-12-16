"""Integration tests for AUT-11, AUT-12, AUT-13, AUT-22, and AUT-30 lifecycles."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.deps import AuthenticatedContext
from app.models.action_proposal import ActionProposal
from app.models.autonomous_execution import AutonomousExecutionJob
from app.models.erp import PurchaseOrder, PurchaseRequisition, Supplier
from app.models.h_approval_request import HApprovalRequest
from app.models.organization import Organization
from app.models.sku import SKU
from app.models.store import Store
from app.models.task_desk import OperationalTask, ServiceTicket, SimulatedNotification
from app.models.user import User
from app.models.warehouse import Warehouse
from app.models.wms import InventoryBalance, StockMovement, TransferRequest
from app.services import event_replay_service, simulated_clock_service
from app.services.autonomous_execution_service import AutonomousExecutionService
from app.services.autonomous_worker_service import AutonomousWorkerService
from app.services.h_approval_service import HApprovalService
from app.services.seed_service import seed_demo_data


def _setup_store(db: Session) -> tuple[Organization, Store, User, list[Warehouse], list[SKU]]:
    store = seed_demo_data(
        db,
        settings=Settings(app_env="test", demo_manager_password="DemoPassword!123"),
    )
    org = db.get(Organization, store.organization_id)
    assert org is not None
    mgr = db.scalar(
        select(User).where(User.store_id == store.id, User.role == "Manager").limit(1)
    )
    assert mgr is not None
    whs = list(db.scalars(select(Warehouse).where(Warehouse.store_id == store.id)).all())
    skus = list(
        db.scalars(select(SKU).where(SKU.store_id == store.id).order_by(SKU.sku_code)).all()
    )
    return org, store, mgr, whs, skus


def test_aut_11_two_phase_task_completion_and_duplicate_replay(db_session: Session) -> None:
    _, store, mgr, whs, skus = _setup_store(db_session)
    sku = skus[0]
    wh = whs[0]

    # Set all other SKUs' shelf_quantity healthy so only sku[0] triggers AUT-11
    for other in db_session.scalars(
        select(InventoryBalance).where(
            InventoryBalance.store_id == store.id,
            InventoryBalance.sku_id != sku.id,
        )
    ).all():
        other.shelf_quantity = 20

    bal = db_session.scalar(
        select(InventoryBalance).where(
            InventoryBalance.store_id == store.id,
            InventoryBalance.warehouse_id == wh.id,
            InventoryBalance.sku_id == sku.id,
        )
    )
    assert bal is not None
    bal.shelf_quantity = 1
    bal.backroom_quantity = 30
    db_session.flush()

    svc = AutonomousExecutionService()
    scan = svc.scan_and_enqueue(
        db_session,
        store=store,
        trigger_type="manual",
        activities=["AUT-11"],
        idempotency_key="aut11-test",
        actor_user_id=mgr.id,
        actor_role=mgr.role,
        process_inline=True,
        commit=False,
    )
    assert scan.jobs_enqueued == 1
    job = db_session.scalar(
        select(AutonomousExecutionJob).where(
            AutonomousExecutionJob.store_id == store.id,
            AutonomousExecutionJob.activity_code == "AUT-11",
        )
    )
    assert job is not None
    assert job.status == "awaiting_task_completion"
    assert job.linked_task_id is not None
    # Inventory must NOT mutate upon assignment
    db_session.refresh(bal)
    assert bal.shelf_quantity == 1
    assert bal.backroom_quantity == 30

    # Replay desk.task_completed twice -> only 1 StockMovement
    sim_now = simulated_clock_service.get_current_time(db_session, store.id)
    event_replay_service.register_events(
        db_session,
        store_id=store.id,
        events=[
            {
                "event_key": "ev-task-done-1",
                "event_type": "desk.task_completed",
                "scheduled_at": sim_now + timedelta(minutes=10),
                "payload": {"task_id": str(job.linked_task_id)},
            },
            {
                "event_key": "ev-task-done-1",
                "event_type": "desk.task_completed",
                "scheduled_at": sim_now + timedelta(minutes=10),
                "payload": {"task_id": str(job.linked_task_id)},
            },
        ],
    )
    event_replay_service.replay_events(db_session, store_id=store.id)
    db_session.refresh(job)
    assert job.status == "queued"
    assert job.lifecycle_stage == "execution"

    worker = AutonomousWorkerService(worker_id="test-w1")
    while worker.run_once(db_session, recover_leases=False) is not None:
        pass
    db_session.refresh(job)
    assert job.status == "completed"
    assert job.verification_evidence_json is not None
    assert job.verification_evidence_json["verified"] is True

    mov_count = db_session.scalar(
        select(func.count(StockMovement.id)).where(
            StockMovement.store_id == store.id,
            StockMovement.reference_id == job.idempotency_key,
        )
    )
    assert mov_count == 1
    assert job.verification_evidence_json["shelf_quantity"] == 20


def test_aut_13_before_aut_12_precedence_h_approval_and_fallback(db_session: Session) -> None:
    _, store, mgr, whs, skus = _setup_store(db_session)
    sku = skus[1]
    wh1, wh2 = whs[0], whs[1]

    b1 = db_session.scalar(
        select(InventoryBalance).where(
            InventoryBalance.store_id == store.id,
            InventoryBalance.warehouse_id == wh1.id,
            InventoryBalance.sku_id == sku.id,
        )
    )
    b2 = db_session.scalar(
        select(InventoryBalance).where(
            InventoryBalance.store_id == store.id,
            InventoryBalance.warehouse_id == wh2.id,
            InventoryBalance.sku_id == sku.id,
        )
    )
    assert b1 is not None and b2 is not None
    # Local shortage in wh1 (2 <= 10) while wh2 has surplus (50 > 15)
    b1.shelf_quantity = 1
    b1.backroom_quantity = 1
    b2.shelf_quantity = 5
    b2.backroom_quantity = 50
    db_session.flush()

    svc = AutonomousExecutionService()
    svc.scan_and_enqueue(
        db_session,
        store=store,
        trigger_type="scheduled",
        activities=["AUT-13", "AUT-12"],
        idempotency_key="prec-1",
        process_inline=True,
        commit=False,
    )

    j13 = db_session.scalar(
        select(AutonomousExecutionJob).where(
            AutonomousExecutionJob.store_id == store.id,
            AutonomousExecutionJob.activity_code == "AUT-13",
            AutonomousExecutionJob.source_ref_id == str(sku.id),
        )
    )
    j12 = db_session.scalar(
        select(AutonomousExecutionJob).where(
            AutonomousExecutionJob.store_id == store.id,
            AutonomousExecutionJob.activity_code == "AUT-12",
            AutonomousExecutionJob.source_ref_id == str(sku.id),
        )
    )
    assert j13 is not None and j13.status == "awaiting_h_approval"
    assert j12 is None  # Suppressed by AUT-13 precedence
    assert j13.h_approval_request_id is not None

    # Zero ActionProposals fabricated for background approvals
    prop_count = db_session.scalar(select(func.count(ActionProposal.id)))
    assert prop_count == 0

    approval = db_session.get(HApprovalRequest, j13.h_approval_request_id)
    assert approval is not None
    assert approval.source_channel == "autonomous_execution"
    assert approval.requested_by_user_id is None

    # Approve HApprovalRequest -> transitions job to queued (unleased), NOT unleased executing
    from app.models.session import UserSession

    sess = UserSession(
        user_id=mgr.id,
        expires_at=datetime.now(UTC) + timedelta(days=1),
    )
    db_session.add(sess)
    db_session.flush()
    ctx = AuthenticatedContext(user=mgr, session=sess)
    h_svc = HApprovalService()
    approved_rec, executed_inline = h_svc.approve_and_execute(
        db_session, ctx, approval.id, reason="Approved transfer"
    )
    assert approved_rec.approval_status == "approved"
    assert approved_rec.decided_by_user_id == mgr.id
    assert executed_inline is False

    db_session.refresh(j13)
    assert j13.status == "queued"
    assert j13.lease_owner is None
    assert j13.lease_expires_at is None
    assert j13.lifecycle_stage == "execution"

    # Duplicate approval callback is idempotent
    _, executed_dup = h_svc.approve_and_execute(
        db_session, ctx, approval.id, reason="Duplicate callback"
    )
    assert executed_dup is False
    db_session.refresh(j13)
    assert j13.status == "queued"

    # Worker claims and executes approved AUT-13
    worker = AutonomousWorkerService(worker_id="test-w-h")
    done_job = worker.run_once(db_session, recover_leases=False)
    assert done_job is not None
    assert done_job.id == j13.id
    assert done_job.status == "completed"
    tr = db_session.get(TransferRequest, approval.target_id)
    assert tr is not None and tr.status == "executed"

    # Now simulate store-wide shortage for another SKU -> AUT-12 prepares PurchaseRequisition
    sku2 = skus[2]
    for b in db_session.scalars(
        select(InventoryBalance).where(
            InventoryBalance.store_id == store.id, InventoryBalance.sku_id == sku2.id
        )
    ).all():
        b.shelf_quantity = 0
        b.backroom_quantity = 0
    if db_session.scalar(select(Supplier).where(Supplier.store_id == store.id)) is None:
        db_session.add(
            Supplier(
                store_id=store.id,
                supplier_code="SUP-1",
                name="Test Supplier",
                lead_time_days=2,
                is_active=True,
            )
        )
    db_session.flush()

    svc.scan_and_enqueue(
        db_session,
        store=store,
        trigger_type="scheduled",
        activities=["AUT-13", "AUT-12"],
        idempotency_key="prec-2",
        process_inline=True,
        commit=False,
    )
    j12_new = db_session.scalar(
        select(AutonomousExecutionJob).where(
            AutonomousExecutionJob.store_id == store.id,
            AutonomousExecutionJob.activity_code == "AUT-12",
            AutonomousExecutionJob.source_ref_id == str(sku2.id),
        )
    )
    assert j12_new is not None and j12_new.status == "awaiting_h_approval"
    assert (
        db_session.scalar(
            select(func.count(PurchaseOrder.id)).where(
                PurchaseOrder.store_id == store.id,
                PurchaseOrder.sku_id == sku2.id,
            )
        )
        == 0
    )
    assert (
        db_session.scalar(
            select(func.count(PurchaseRequisition.id)).where(
                PurchaseRequisition.store_id == store.id,
                PurchaseRequisition.status == "pending",
            )
        )
        >= 1
    )


def test_aut_22_complaint_replay_and_aut_30_notifications(db_session: Session) -> None:
    _, store, _, _, _ = _setup_store(db_session)
    sim_now = simulated_clock_service.get_current_time(db_session, store.id)

    # AUT-22 via desk.customer_complaint replay
    event_replay_service.register_events(
        db_session,
        store_id=store.id,
        events=[
            {
                "event_key": "cmp-ev-1",
                "event_type": "desk.customer_complaint",
                "scheduled_at": sim_now + timedelta(minutes=1),
                "payload": {
                    "complaint_ref": "CMP-001",
                    "category": "product_quality",
                    "description": "Spoiled milk carton",
                    "severity": "critical",
                },
            },
            {
                "event_key": "cmp-ev-1",
                "event_type": "desk.customer_complaint",
                "scheduled_at": sim_now + timedelta(minutes=1),
                "payload": {
                    "complaint_ref": "CMP-001",
                    "category": "product_quality",
                    "description": "Spoiled milk carton",
                    "severity": "critical",
                },
            },
        ],
    )
    event_replay_service.replay_events(db_session, store_id=store.id)
    worker = AutonomousWorkerService(worker_id="test-w-22")
    processed_22: list[AutonomousExecutionJob] = []
    while True:
        item = worker.run_once(db_session, recover_leases=False)
        if item is None:
            break
        processed_22.append(item)
    assert any(j.activity_code == "AUT-22" and j.status == "completed" for j in processed_22)
    ticket_cnt = db_session.scalar(
        select(func.count(ServiceTicket.id)).where(
            ServiceTicket.store_id == store.id,
            ServiceTicket.title.contains("CMP-001"),
        )
    )
    assert ticket_cnt == 1

    # AUT-30 overdue task reminder -> escalation
    from app.models.employee import Employee

    sim_now = simulated_clock_service.get_current_time(db_session, store.id)

    emp_id = db_session.scalar(
        select(Employee.id)
        .where(Employee.store_id == store.id, Employee.is_active.is_(True))
        .limit(1)
    )
    task = OperationalTask(
        store_id=store.id,
        task_ref="TASK-OVERDUE-1",
        title="Audit freezer temp",
        description="Overdue check",
        assigned_employee_id=emp_id,
        priority="high",
        status="open",
        due_at=sim_now - timedelta(minutes=45),
        created_at=sim_now - timedelta(hours=2),
        updated_at=sim_now - timedelta(hours=2),
    )
    db_session.add(task)
    db_session.flush()

    svc = AutonomousExecutionService()
    svc.scan_and_enqueue(
        db_session,
        store=store,
        trigger_type="scheduled",
        activities=["AUT-30"],
        idempotency_key="aut30-rem",
        process_inline=True,
        commit=False,
    )
    notifs = list(
        db_session.scalars(
            select(SimulatedNotification).where(SimulatedNotification.task_id == task.id)
        ).all()
    )
    assert len(notifs) == 1
    assert notifs[0].notification_type == "reminder"
    assert notifs[0].recipient_type == "employee"

    # Advance simulated clock past escalation SLA -> escalates to manager
    simulated_clock_service.advance_clock(
        db_session,
        store_id=store.id,
        target_time=sim_now + timedelta(minutes=150),
    )
    svc.scan_and_enqueue(
        db_session,
        store=store,
        trigger_type="scheduled",
        activities=["AUT-30"],
        idempotency_key="aut30-esc",
        process_inline=True,
        commit=False,
    )
    db_session.refresh(task)
    assert task.escalation_level == 1
    assert task.escalated_at is not None
    assert task.status == "open"
    esc_notifs = list(
        db_session.scalars(
            select(SimulatedNotification).where(
                SimulatedNotification.task_id == task.id,
                SimulatedNotification.notification_type == "escalation",
            )
        ).all()
    )
    assert len(esc_notifs) == 1
    assert esc_notifs[0].recipient_type == "manager"

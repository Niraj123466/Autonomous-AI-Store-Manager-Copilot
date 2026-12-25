"""Integration tests for AUT-11, AUT-12, AUT-13, AUT-22, and AUT-30 lifecycles."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker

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
from conftest import _truncate_test_database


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


def test_aut_11_two_phase_task_completion_and_duplicate_replay(
    test_database_url: str | None,
) -> None:
    if not test_database_url:
        pytest.skip("TEST_DATABASE_URL required")
    engine = create_engine(
        test_database_url, pool_pre_ping=True, pool_reset_on_return="rollback"
    )
    SessionLocal = sessionmaker(
        bind=engine, autoflush=False, autocommit=False, expire_on_commit=False
    )
    try:
        with SessionLocal() as setup_db:
            _, store, mgr, whs, skus = _setup_store(setup_db)
            sku = skus[0]
            wh = whs[0]

            # Set all other SKUs' shelf_quantity healthy so only sku[0] triggers AUT-11
            for other in setup_db.scalars(
                select(InventoryBalance).where(
                    InventoryBalance.store_id == store.id,
                    InventoryBalance.sku_id != sku.id,
                )
            ).all():
                other.shelf_quantity = 20

            bal = setup_db.scalar(
                select(InventoryBalance).where(
                    InventoryBalance.store_id == store.id,
                    InventoryBalance.warehouse_id == wh.id,
                    InventoryBalance.sku_id == sku.id,
                )
            )
            assert bal is not None
            bal.shelf_quantity = 1
            bal.backroom_quantity = 30
            setup_db.commit()
            store_id = store.id
            wh_id = wh.id
            sku_id = sku.id
            mgr_id = mgr.id
            mgr_role = mgr.role

        svc = AutonomousExecutionService()
        with SessionLocal() as scan_db:
            store_row = scan_db.get(Store, store_id)
            assert store_row is not None
            scan = svc.scan_and_enqueue(
                scan_db,
                store=store_row,
                trigger_type="manual",
                activities=["AUT-11"],
                idempotency_key="aut11-test",
                actor_user_id=mgr_id,
                actor_role=mgr_role,
                process_inline=True,
                commit=True,
            )
            assert scan.jobs_enqueued == 1

        with SessionLocal() as check_db:
            job = check_db.scalar(
                select(AutonomousExecutionJob).where(
                    AutonomousExecutionJob.store_id == store_id,
                    AutonomousExecutionJob.activity_code == "AUT-11",
                )
            )
            assert job is not None
            assert job.status == "awaiting_task_completion"
            assert job.linked_task_id is not None
            job_id = job.id
            job_idem = job.idempotency_key
            linked_task_id = job.linked_task_id
            # Inventory must NOT mutate upon assignment
            bal_check = check_db.scalar(
                select(InventoryBalance).where(
                    InventoryBalance.store_id == store_id,
                    InventoryBalance.warehouse_id == wh_id,
                    InventoryBalance.sku_id == sku_id,
                )
            )
            assert bal_check is not None
            assert bal_check.shelf_quantity == 1
            assert bal_check.backroom_quantity == 30

            # Replay desk.task_completed twice -> only 1 StockMovement
            sim_now = simulated_clock_service.get_current_time(check_db, store_id)
            event_replay_service.register_events(
                check_db,
                store_id=store_id,
                events=[
                    {
                        "event_key": "ev-task-done-1",
                        "event_type": "desk.task_completed",
                        "scheduled_at": sim_now + timedelta(minutes=10),
                        "payload": {"task_id": str(linked_task_id)},
                    },
                    {
                        "event_key": "ev-task-done-1",
                        "event_type": "desk.task_completed",
                        "scheduled_at": sim_now + timedelta(minutes=10),
                        "payload": {"task_id": str(linked_task_id)},
                    },
                ],
            )
            event_replay_service.replay_events(check_db, store_id=store_id)
            check_db.commit()

        with SessionLocal() as verify_db:
            job = verify_db.get(AutonomousExecutionJob, job_id)
            assert job is not None
            assert job.status == "queued"
            assert job.lifecycle_stage == "execution"

        worker = AutonomousWorkerService(worker_id="test-w1")
        while True:
            with SessionLocal() as w_db:
                if worker.run_once(w_db, recover_leases=False) is None:
                    break

        with SessionLocal() as verify_db:
            job = verify_db.get(AutonomousExecutionJob, job_id)
            assert job is not None
            assert job.status == "completed", f"{job.error_code}: {job.error_summary}"
            assert job.verification_evidence_json is not None
            assert job.verification_evidence_json["verified"] is True

            mov_count = verify_db.scalar(
                select(func.count(StockMovement.id)).where(
                    StockMovement.store_id == store_id,
                    StockMovement.reference_id == job_idem,
                )
            )
            assert mov_count == 1
            assert job.verification_evidence_json["shelf_quantity"] == 20
    finally:
        engine.dispose()
        _truncate_test_database(test_database_url)


def test_aut_13_before_aut_12_precedence_h_approval_and_fallback(
    test_database_url: str | None,
) -> None:
    if not test_database_url:
        pytest.skip("TEST_DATABASE_URL required")
    engine = create_engine(
        test_database_url, pool_pre_ping=True, pool_reset_on_return="rollback"
    )
    SessionLocal = sessionmaker(
        bind=engine, autoflush=False, autocommit=False, expire_on_commit=False
    )
    try:
        with SessionLocal() as db_session:
            _, store, mgr, whs, skus = _setup_store(db_session)
            store_id = store.id
            mgr_id = mgr.id
            sku = skus[1]
            sku_id = sku.id
            sku2_id = skus[2].id
            wh1, wh2 = whs[0], whs[1]

            b1 = db_session.scalar(
                select(InventoryBalance).where(
                    InventoryBalance.store_id == store_id,
                    InventoryBalance.warehouse_id == wh1.id,
                    InventoryBalance.sku_id == sku_id,
                )
            )
            b2 = db_session.scalar(
                select(InventoryBalance).where(
                    InventoryBalance.store_id == store_id,
                    InventoryBalance.warehouse_id == wh2.id,
                    InventoryBalance.sku_id == sku_id,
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
                    AutonomousExecutionJob.store_id == store_id,
                    AutonomousExecutionJob.activity_code == "AUT-13",
                    AutonomousExecutionJob.source_ref_id == str(sku_id),
                )
            )
            j12 = db_session.scalar(
                select(AutonomousExecutionJob).where(
                    AutonomousExecutionJob.store_id == store_id,
                    AutonomousExecutionJob.activity_code == "AUT-12",
                    AutonomousExecutionJob.source_ref_id == str(sku_id),
                )
            )
            assert j13 is not None and j13.status == "awaiting_h_approval"
            assert j12 is None  # Suppressed by AUT-13 precedence
            assert j13.h_approval_request_id is not None
            j13_id = j13.id
            approval_id = j13.h_approval_request_id

            # Zero ActionProposals fabricated for background approvals
            prop_count = db_session.scalar(select(func.count(ActionProposal.id)))
            assert prop_count == 0

            approval = db_session.get(HApprovalRequest, approval_id)
            assert approval is not None
            assert approval.source_channel == "autonomous_execution"
            assert approval.requested_by_user_id is None
            target_id = approval.target_id
            db_session.commit()

        # Approve HApprovalRequest in its own Manager transaction
        from app.models.session import UserSession
        from app.models.user import User

        with SessionLocal() as mgr_db:
            mgr_row = mgr_db.get(User, mgr_id)
            assert mgr_row is not None
            sess = UserSession(
                user_id=mgr_row.id,
                expires_at=datetime.now(UTC) + timedelta(days=1),
            )
            mgr_db.add(sess)
            mgr_db.flush()
            ctx = AuthenticatedContext(user=mgr_row, session=sess)
            h_svc = HApprovalService()
            approved_rec, executed_inline = h_svc.approve_and_execute(
                mgr_db, ctx, approval_id, reason="Approved transfer"
            )
            assert approved_rec.approval_status == "approved"
            assert approved_rec.decided_by_user_id == mgr_id
            assert executed_inline is False

            j13_chk = mgr_db.get(AutonomousExecutionJob, j13_id)
            assert j13_chk is not None
            assert j13_chk.status == "queued"
            assert j13_chk.lease_owner is None
            assert j13_chk.lease_expires_at is None
            assert j13_chk.lifecycle_stage == "execution"

            # Duplicate approval callback is idempotent
            _, executed_dup = h_svc.approve_and_execute(
                mgr_db, ctx, approval_id, reason="Duplicate callback"
            )
            assert executed_dup is False
            mgr_db.refresh(j13_chk)
            assert j13_chk.status == "queued"
            mgr_db.commit()

        # Worker claims and executes approved AUT-13 in its own system_worker transaction
        worker = AutonomousWorkerService(worker_id="test-w-h")
        with SessionLocal() as w_db:
            done_job = worker.run_once(w_db, recover_leases=False)
            assert done_job is not None
            assert done_job.id == j13_id
            assert done_job.status == "completed"
            tr = w_db.get(TransferRequest, target_id)
            assert tr is not None and tr.status == "executed"

        # Now simulate store-wide shortage for another SKU -> AUT-12 prepares PurchaseRequisition
        with SessionLocal() as db_session:
            store_row = db_session.get(Store, store_id)
            assert store_row is not None
            for b in db_session.scalars(
                select(InventoryBalance).where(
                    InventoryBalance.store_id == store_id, InventoryBalance.sku_id == sku2_id
                )
            ).all():
                b.shelf_quantity = 0
                b.backroom_quantity = 0
            if db_session.scalar(select(Supplier).where(Supplier.store_id == store_id)) is None:
                db_session.add(
                    Supplier(
                        store_id=store_id,
                        supplier_code="SUP-1",
                        name="Test Supplier",
                        lead_time_days=2,
                        is_active=True,
                    )
                )
            db_session.flush()

            svc = AutonomousExecutionService()
            svc.scan_and_enqueue(
                db_session,
                store=store_row,
                trigger_type="scheduled",
                activities=["AUT-13", "AUT-12"],
                idempotency_key="prec-2",
                process_inline=True,
                commit=False,
            )
            j12_new = db_session.scalar(
                select(AutonomousExecutionJob).where(
                    AutonomousExecutionJob.store_id == store_id,
                    AutonomousExecutionJob.activity_code == "AUT-12",
                    AutonomousExecutionJob.source_ref_id == str(sku2_id),
                )
            )
            assert j12_new is not None and j12_new.status == "awaiting_h_approval"
            assert (
                db_session.scalar(
                    select(func.count(PurchaseOrder.id)).where(
                        PurchaseOrder.store_id == store_id,
                        PurchaseOrder.sku_id == sku2_id,
                    )
                )
                == 0
            )
            assert (
                db_session.scalar(
                    select(func.count(PurchaseRequisition.id)).where(
                        PurchaseRequisition.store_id == store_id,
                        PurchaseRequisition.status == "pending",
                    )
                )
                >= 1
            )
            db_session.commit()
    finally:
        engine.dispose()
        _truncate_test_database(test_database_url)


def test_aut_22_complaint_replay_and_aut_30_notifications(
    test_database_url: str | None,
) -> None:
    if not test_database_url:
        pytest.skip("TEST_DATABASE_URL required")
    engine = create_engine(
        test_database_url, pool_pre_ping=True, pool_reset_on_return="rollback"
    )
    SessionLocal = sessionmaker(
        bind=engine, autoflush=False, autocommit=False, expire_on_commit=False
    )
    try:
        with SessionLocal() as setup_db:
            _, store, _, _, _ = _setup_store(setup_db)
            store_id = store.id
            sim_now = simulated_clock_service.get_current_time(setup_db, store_id)

            # AUT-22 via desk.customer_complaint replay
            event_replay_service.register_events(
                setup_db,
                store_id=store_id,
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
            event_replay_service.replay_events(setup_db, store_id=store_id)
            setup_db.commit()

        worker = AutonomousWorkerService(worker_id="test-w-22")
        processed_22_statuses: list[tuple[str, str]] = []
        while True:
            with SessionLocal() as w_db:
                item = worker.run_once(w_db, recover_leases=False)
                if item is None:
                    break
                processed_22_statuses.append((item.activity_code, item.status))
        assert ("AUT-22", "completed") in processed_22_statuses

        from app.models.employee import Employee

        with SessionLocal() as setup_30_db:
            ticket_cnt = setup_30_db.scalar(
                select(func.count(ServiceTicket.id)).where(
                    ServiceTicket.store_id == store_id,
                    ServiceTicket.title.contains("CMP-001"),
                )
            )
            assert ticket_cnt == 1

            # AUT-30 overdue task reminder -> escalation
            sim_now = simulated_clock_service.get_current_time(setup_30_db, store_id)
            emp_id = setup_30_db.scalar(
                select(Employee.id)
                .where(Employee.store_id == store_id, Employee.is_active.is_(True))
                .limit(1)
            )
            task = OperationalTask(
                store_id=store_id,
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
            setup_30_db.add(task)
            setup_30_db.commit()
            task_id = task.id

        svc = AutonomousExecutionService()
        with SessionLocal() as rem_db:
            store_row = rem_db.get(Store, store_id)
            assert store_row is not None
            svc.scan_and_enqueue(
                rem_db,
                store=store_row,
                trigger_type="scheduled",
                activities=["AUT-30"],
                idempotency_key="aut30-rem",
                process_inline=True,
                commit=True,
            )

        with SessionLocal() as adv_db:
            notifs = list(
                adv_db.scalars(
                    select(SimulatedNotification).where(SimulatedNotification.task_id == task_id)
                ).all()
            )
            assert len(notifs) == 1
            assert notifs[0].notification_type == "reminder"
            assert notifs[0].recipient_type == "employee"

            # Advance simulated clock past escalation SLA -> escalates to manager
            simulated_clock_service.advance_clock(
                adv_db,
                store_id=store_id,
                target_time=sim_now + timedelta(minutes=150),
            )
            adv_db.commit()

        with SessionLocal() as esc_db:
            store_row = esc_db.get(Store, store_id)
            assert store_row is not None
            svc.scan_and_enqueue(
                esc_db,
                store=store_row,
                trigger_type="scheduled",
                activities=["AUT-30"],
                idempotency_key="aut30-esc",
                process_inline=True,
                commit=True,
            )

        with SessionLocal() as verify_db:
            task_row = verify_db.get(OperationalTask, task_id)
            assert task_row is not None
            assert task_row.escalation_level == 1
            assert task_row.escalated_at is not None
            assert task_row.status == "open"
            esc_notifs = list(
                verify_db.scalars(
                    select(SimulatedNotification).where(
                        SimulatedNotification.task_id == task_id,
                        SimulatedNotification.notification_type == "escalation",
                    )
                ).all()
            )
            assert len(esc_notifs) == 1
            assert esc_notifs[0].recipient_type == "manager"
    finally:
        engine.dispose()
        _truncate_test_database(test_database_url)

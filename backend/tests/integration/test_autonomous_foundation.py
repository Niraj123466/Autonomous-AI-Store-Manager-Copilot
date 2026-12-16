"""PostgreSQL integration tests for Feature 006 foundational schema, repo, and notifications."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.adapters.exceptions import DomainInvariantError
from app.adapters.simulated.task_desk_adapter import SimulatedTaskServiceDeskAdapter
from app.core.config import Settings
from app.models.autonomous_execution import AutonomousExecutionJob
from app.models.employee import Employee
from app.models.organization import Organization
from app.models.store import Store
from app.models.task_desk import OperationalTask, SimulatedNotification
from app.models.user import User
from app.repositories.autonomous_execution_repository import AutonomousExecutionRepository
from app.services.seed_service import seed_demo_data


def _seed_two_stores(db: Session) -> tuple[Organization, Store, Store, User]:
    store_a = seed_demo_data(
        db,
        settings=Settings(app_env="test", demo_manager_password="DemoPassword!123"),
    )
    org_a = db.get(Organization, store_a.organization_id)
    assert org_a is not None
    store_b = Store(
        organization_id=org_a.id,
        code="STORE-002",
        name="Secondary Store",
        timezone="UTC",
        is_active=True,
    )
    db.add(store_b)
    db.flush()

    mgr_b = User(
        organization_id=org_a.id,
        store_id=store_b.id,
        email="mgr.b@example.com",
        full_name="Manager B",
        password_hash="hashed",
        role="Manager",
        is_active=True,
    )
    db.add(mgr_b)
    db.flush()
    return org_a, store_a, store_b, mgr_b


def test_pause_fence_and_lease_recovery_by_stage(db_session: Session) -> None:
    org_a, store_a, _, _ = _seed_two_stores(db_session)
    repo = AutonomousExecutionRepository()
    now = datetime.now(UTC)

    state = repo.ensure_and_lock_state(
        db_session, organization_id=org_a.id, store_id=store_a.id
    )
    state.status = "paused"
    db_session.flush()

    job = AutonomousExecutionJob(
        organization_id=org_a.id,
        store_id=store_a.id,
        activity_code="AUT-22",
        classification="A",
        trigger_type="event_replay",
        source_ref_type="customer_complaint",
        source_ref_id="cmp-1",
        idempotency_key="job-pause-1",
        status="queued",
        lifecycle_stage="detection",
        triggered_at_sim_time=now,
    )
    repo.enqueue_job_idempotent(db_session, job)

    # Paused store must not be claimed
    assert (
        repo.claim_next_job(db_session, worker_id="w1", lease_seconds=60, now=now) is None
    )

    # Resume -> claimable
    state.status = "active"
    db_session.flush()
    claimed = repo.claim_next_job(db_session, worker_id="w1", lease_seconds=60, now=now)
    assert claimed is not None
    assert claimed.status == "evaluating"
    assert claimed.lease_owner == "w1"
    assert claimed.lease_expires_at is not None

    # Expired evaluating lease -> backoff retry
    claimed.lease_expires_at = now - timedelta(seconds=1)
    db_session.flush()
    res1 = repo.find_and_recover_expired_leases(db_session, now=now, backoff_base_seconds=10)
    assert res1.evaluating_requeued == 1
    assert claimed.status == "queued"
    assert claimed.attempt_count == 1

    # Expired executing lease -> reconciliation_required (never blind retry)
    claimed.status = "executing"
    claimed.lease_owner = "w1"
    claimed.lease_expires_at = now - timedelta(seconds=1)
    db_session.flush()
    res2 = repo.find_and_recover_expired_leases(db_session, now=now)
    assert res2.executing_reconciliation == 1
    assert claimed.status == "reconciliation_required"

    # Expired verifying lease -> requeued in verification stage
    claimed.status = "verifying"
    claimed.lifecycle_stage = "verification"
    claimed.lease_owner = "w1"
    claimed.lease_expires_at = now - timedelta(seconds=1)
    db_session.flush()
    res3 = repo.find_and_recover_expired_leases(db_session, now=now)
    assert res3.verifying_requeued == 1
    assert claimed.status == "queued"
    assert claimed.lifecycle_stage == "verification"


def test_shortage_scope_mutual_exclusion_includes_reconciliation_required(
    db_session: Session,
) -> None:
    org_a, store_a, _, _ = _seed_two_stores(db_session)
    repo = AutonomousExecutionRepository()
    now = datetime.now(UTC)

    j13 = AutonomousExecutionJob(
        organization_id=org_a.id,
        store_id=store_a.id,
        activity_code="AUT-13",
        classification="H",
        trigger_type="scheduled",
        source_ref_type="sku",
        source_ref_id="sku-1",
        shortage_scope_key="sku:sku-1",
        idempotency_key="aut13-sku-1",
        status="reconciliation_required",
        lifecycle_stage="execution",
        triggered_at_sim_time=now,
    )
    repo.enqueue_job_idempotent(db_session, j13)

    assert (
        repo.has_active_shortage_job(
            db_session,
            organization_id=org_a.id,
            store_id=store_a.id,
            shortage_scope_key="sku:sku-1",
        )
        is not None
    )

    j12 = AutonomousExecutionJob(
        organization_id=org_a.id,
        store_id=store_a.id,
        activity_code="AUT-12",
        classification="H",
        trigger_type="scheduled",
        source_ref_type="sku",
        source_ref_id="sku-1",
        shortage_scope_key="sku:sku-1",
        idempotency_key="aut12-sku-1",
        status="queued",
        lifecycle_stage="detection",
        triggered_at_sim_time=now,
    )
    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(j12)
        db_session.flush()


def test_simulated_notification_recipients_idempotency_and_tenant_fk(
    db_session: Session,
) -> None:
    org_a, store_a, store_b, mgr_b = _seed_two_stores(db_session)
    now = datetime.now(UTC)
    emp = db_session.execute(
        text("SELECT id FROM employees WHERE store_id = :sid LIMIT 1"),
        {"sid": store_a.id},
    ).scalar_one()
    task = OperationalTask(
        store_id=store_a.id,
        task_ref="TASK-NOTIFY-1",
        title="Restock Aisle 1",
        description="Overdue task",
        assigned_employee_id=emp,
        priority="high",
        status="open",
        due_at=now - timedelta(hours=2),
        created_at=now - timedelta(hours=4),
        updated_at=now - timedelta(hours=4),
    )
    db_session.add(task)
    db_session.flush()

    desk = SimulatedTaskServiceDeskAdapter(db_session)
    n1 = desk.send_notification(
        store_id=store_a.id,
        task_id=task.id,
        recipient_type="employee",
        recipient_employee_id=emp,
        notification_type="reminder",
        escalation_level=0,
        idempotency_key="rem-1",
        message="Task overdue reminder",
    )
    assert n1["deduplicated"] is False

    n1_dup = desk.send_notification(
        store_id=store_a.id,
        task_id=task.id,
        recipient_type="employee",
        recipient_employee_id=emp,
        notification_type="reminder",
        escalation_level=0,
        idempotency_key="rem-1",
        message="Task overdue reminder",
    )
    assert n1_dup["deduplicated"] is True
    assert n1_dup["id"] == n1["id"]

    # Cross-store Manager recipient rejected
    with pytest.raises(DomainInvariantError):
        desk.send_notification(
            store_id=store_a.id,
            task_id=task.id,
            recipient_type="manager",
            recipient_user_id=mgr_b.id,
            notification_type="escalation",
            escalation_level=1,
            idempotency_key="esc-cross",
            message="Cross-store manager should fail",
        )

    # Single-recipient CHECK constraint enforced at DB level
    bad = SimulatedNotification(
        organization_id=org_a.id,
        store_id=store_a.id,
        task_id=task.id,
        recipient_type="employee",
        recipient_employee_id=emp,
        recipient_user_id=mgr_b.id,
        notification_type="reminder",
        escalation_level=0,
        idempotency_key="bad-both",
        message="Invalid both recipients",
        sent_at_sim_time=now,
    )
    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(bad)
        db_session.flush()

    # Cross-store employee FK rejected at DB level
    emp_b = Employee(
        store_id=store_b.id,
        employee_code="EMP-B1",
        full_name="Store B Employee",
        job_role="clerk",
        is_active=True,
    )
    db_session.add(emp_b)
    db_session.flush()
    bad_fk = SimulatedNotification(
        organization_id=org_a.id,
        store_id=store_a.id,
        task_id=task.id,
        recipient_type="employee",
        recipient_employee_id=emp_b.id,
        recipient_user_id=None,
        notification_type="reminder",
        escalation_level=0,
        idempotency_key=f"bad-fk-{uuid.uuid4()}",
        message="Cross-store employee FK",
        sent_at_sim_time=now,
    )
    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(bad_fk)
        db_session.flush()

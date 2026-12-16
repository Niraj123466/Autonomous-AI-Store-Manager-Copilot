"""Integration tests for worker lease recovery, pause/resume, API auth, and isolation."""

from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.security import create_access_token
from app.models.autonomous_execution import AutonomousExecutionJob
from app.models.monitoring import MonitoringState
from app.models.organization import Organization
from app.models.policy_record import PolicyRecord
from app.models.session import UserSession
from app.models.store import Store
from app.models.task_desk import CustomerComplaint
from app.models.user import User
from app.repositories.autonomous_execution_repository import AutonomousExecutionRepository
from app.services.autonomous_execution_service import AutonomousExecutionService
from app.services.seed_service import seed_demo_data


def test_api_pause_resume_monitoring_independence_and_policy_isolation(
    client: TestClient, db_session: Session
) -> None:
    store = seed_demo_data(
        db_session,
        settings=Settings(app_env="test", demo_manager_password="DemoPassword!123"),
    )
    mgr = db_session.scalar(
        select(User).where(User.store_id == store.id, User.role == "Manager").limit(1)
    )
    assert mgr is not None
    sess = UserSession(user_id=mgr.id, expires_at=datetime.now(UTC) + timedelta(days=1))
    db_session.add(sess)
    db_session.flush()
    token = create_access_token(
        user_id=mgr.id,
        organization_id=store.organization_id,
        store_id=store.id,
        role=mgr.role,
        session_id=sess.id,
        settings=get_settings(),
    )
    headers = {"Authorization": f"Bearer {token}"}

    # MonitoringState remains active when AutonomousExecutionState is paused
    db_session.add(
        MonitoringState(
            organization_id=store.organization_id,
            store_id=store.id,
            status="active",
        )
    )
    db_session.flush()

    pause_resp = client.post(
        f"/api/v1/stores/{store.id}/executions/pause",
        json={"reason": "Physical inventory"},
        headers=headers,
    )
    assert pause_resp.status_code == 200
    assert pause_resp.json()["status"] == "paused"

    mon_state = db_session.scalar(
        select(MonitoringState).where(MonitoringState.store_id == store.id)
    )
    assert mon_state is not None and mon_state.status == "active"

    scan_paused = client.post(
        f"/api/v1/stores/{store.id}/executions/scan",
        json={"idempotency_key": "paused-scan-1"},
        headers=headers,
    )
    assert scan_paused.status_code == 200
    assert scan_paused.json()["status"] == "skipped_paused"
    assert scan_paused.json()["jobs_enqueued"] == 0

    resume_resp = client.post(
        f"/api/v1/stores/{store.id}/executions/resume",
        json={"reason": "Done"},
        headers=headers,
    )
    assert resume_resp.status_code == 200
    assert resume_resp.json()["status"] == "active"

    # Excluded activity rejected with 422
    bad_act = client.post(
        f"/api/v1/stores/{store.id}/executions/scan",
        json={"activities": ["AUT-14"]},
        headers=headers,
    )
    assert bad_act.status_code == 422

    # Invalid policy blocks only the affected activity without crashing unrelated activities
    db_session.add(
        PolicyRecord(
            organization_id=store.organization_id,
            store_id=store.id,
            policy_key="autonomous.replenishment",
            policy_value_json={"shelf_min_qty": 100, "shelf_target_qty": 10},
        )
    )
    db_session.flush()
    partial_scan = client.post(
        f"/api/v1/stores/{store.id}/executions/scan",
        json={"activities": ["AUT-11", "AUT-22"], "idempotency_key": "partial-pol"},
        headers=headers,
    )
    assert partial_scan.status_code == 200
    assert partial_scan.json()["status"] == "partial_failure"


def test_cross_tenant_rbac_scheduled_auth_and_reconciliation(
    client: TestClient, db_session: Session, monkeypatch: object
) -> None:
    store = seed_demo_data(
        db_session,
        settings=Settings(app_env="test", demo_manager_password="DemoPassword!123"),
    )
    other_org = Organization(code="org-other-006", name="Other Org")
    db_session.add(other_org)
    db_session.flush()
    other_store = Store(
        organization_id=other_org.id,
        code="STORE-OTHER",
        name="Other Store",
        timezone="UTC",
        is_active=True,
    )
    db_session.add(other_store)
    db_session.flush()

    mgr = db_session.scalar(
        select(User).where(User.store_id == store.id, User.role == "Manager").limit(1)
    )
    assert mgr is not None
    sess = UserSession(user_id=mgr.id, expires_at=datetime.now(UTC) + timedelta(days=1))
    db_session.add(sess)
    db_session.flush()
    mgr_token = create_access_token(
        user_id=mgr.id,
        organization_id=store.organization_id,
        store_id=store.id,
        role=mgr.role,
        session_id=sess.id,
        settings=get_settings(),
    )
    mgr_headers = {"Authorization": f"Bearer {mgr_token}"}

    # Cross-org access denied
    assert (
        client.get(
            f"/api/v1/stores/{other_store.id}/executions/state", headers=mgr_headers
        ).status_code
        == 403
    )

    # Manager JWT rejected on /executions/scheduled-runs
    sched_mgr = client.post(
        "/api/v1/executions/scheduled-runs",
        json={
            "organization_id": str(store.organization_id),
            "store_id": str(store.id),
            "idempotency_key": "sched-mgr-nope",
        },
        headers=mgr_headers,
    )
    assert sched_mgr.status_code == 403

    # Manual reconciliation requires source-system read-back verification
    now = datetime.now(UTC)
    cmp = CustomerComplaint(
        store_id=store.id,
        complaint_ref="CMP-REC-1",
        category="service",
        description="Long queue",
        severity="high",
        reported_at=now,
    )
    db_session.add(cmp)
    db_session.flush()

    job = AutonomousExecutionJob(
        organization_id=store.organization_id,
        store_id=store.id,
        activity_code="AUT-22",
        classification="A",
        trigger_type="manual",
        source_ref_type="customer_complaint",
        source_ref_id=str(cmp.id),
        idempotency_key="rec-job-1",
        status="reconciliation_required",
        lifecycle_stage="execution",
        payload_json={"complaint_id": str(cmp.id)},
        triggered_at_sim_time=now,
    )
    AutonomousExecutionRepository().enqueue_job_idempotent(db_session, job)
    db_session.flush()

    # confirm_completed fails if ServiceTicket does not exist
    rec_fail = client.post(
        f"/api/v1/stores/{store.id}/executions/jobs/{job.id}/reconcile",
        json={"resolution": "confirm_completed", "operator_note": "Checked ticket"},
        headers=mgr_headers,
    )
    assert rec_fail.status_code == 409

    # mark_failed succeeds with audit
    rec_ok = client.post(
        f"/api/v1/stores/{store.id}/executions/jobs/{job.id}/reconcile",
        json={"resolution": "mark_failed", "operator_note": "Confirmed not created"},
        headers=mgr_headers,
    )
    assert rec_ok.status_code == 200
    assert rec_ok.json()["status"] == "failed"

    # Crash after claiming approved H-type job -> reconciliation_required
    h_job = AutonomousExecutionJob(
        organization_id=store.organization_id,
        store_id=store.id,
        activity_code="AUT-12",
        classification="H",
        trigger_type="scheduled",
        source_ref_type="sku",
        source_ref_id="sku-crash",
        idempotency_key="crash-h-1",
        status="executing",
        lifecycle_stage="execution",
        lease_owner="dead-worker",
        lease_expires_at=now - timedelta(seconds=5),
        triggered_at_sim_time=now,
    )
    AutonomousExecutionRepository().enqueue_job_idempotent(db_session, h_job)
    res = AutonomousExecutionRepository().find_and_recover_expired_leases(db_session, now=now)
    assert res.executing_reconciliation == 1
    assert h_job.status == "reconciliation_required"
    _ = AutonomousExecutionService

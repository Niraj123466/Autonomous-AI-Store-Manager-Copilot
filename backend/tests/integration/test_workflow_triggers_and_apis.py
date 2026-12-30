"""PostgreSQL integration tests for Phase 3 C.4 Triggers, Scheduler, Events & REST APIs."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.security import create_access_token, hash_password
from app.models.activity import ActivityDefinition, ActivityVersion
from app.models.organization import Organization
from app.models.session import UserSession
from app.models.simulation import SimulatedClock
from app.models.store import Store
from app.models.user import User
from app.models.workflow import WorkflowDefinition, WorkflowExecution, WorkflowTrigger
from app.services.workflow_event_dispatcher import WorkflowEventDispatcher
from app.services.workflow_scheduler_service import WorkflowSchedulerService


def _setup_org_and_users(db: Session) -> dict[str, Any]:
    org = Organization(code=f"API-ORG-{uuid.uuid4().hex[:6]}", name="API Org")
    db.add(org)
    db.flush()

    s1 = Store(organization_id=org.id, code="S1", name="Store 1", timezone="UTC")
    s2 = Store(organization_id=org.id, code="S2", name="Store 2", timezone="UTC")
    db.add_all([s1, s2])
    db.flush()

    admin = User(
        organization_id=org.id,
        store_id=None,
        email=f"admin-{uuid.uuid4().hex[:6]}@example.com",
        password_hash=hash_password("Pass123!"),
        full_name="Admin",
        role="Administrator",
        is_active=True,
    )
    mgr1 = User(
        organization_id=org.id,
        store_id=s1.id,
        email=f"mgr1-{uuid.uuid4().hex[:6]}@example.com",
        password_hash=hash_password("Pass123!"),
        full_name="Manager 1",
        role="Manager",
        is_active=True,
    )
    db.add_all([admin, mgr1])
    db.flush()

    sess_admin = UserSession(
        user_id=admin.id,
        expires_at=datetime.now(UTC) + timedelta(hours=2),
    )
    sess_mgr1 = UserSession(
        user_id=mgr1.id,
        expires_at=datetime.now(UTC) + timedelta(hours=2),
    )
    db.add_all([sess_admin, sess_mgr1])
    db.flush()

    act = ActivityDefinition(
        organization_id=org.id,
        store_id=s1.id,
        activity_code=f"act-{uuid.uuid4().hex[:6]}",
        name="API Test Activity",
        department="inventory",
        activity_kind="autonomous",
        creation_source="api",
        status="published",
    )
    db.add(act)
    db.flush()

    act_ver = ActivityVersion(
        organization_id=org.id,
        store_id=s1.id,
        activity_definition_id=act.id,
        version_number=1,
        version_status="published",
        autonomy_tier="auto_execute",
        spec_json={"steps": []},
        spec_hash="a" * 64,
    )
    db.add(act_ver)
    db.flush()
    act.active_version_id = act_ver.id

    token_admin = create_access_token(
        user_id=admin.id,
        session_id=sess_admin.id,
        organization_id=org.id,
        store_id=None,
        role="Administrator",
    )
    token_mgr1 = create_access_token(
        user_id=mgr1.id,
        session_id=sess_mgr1.id,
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
        "mgr1": mgr1,
        "act": act,
        "act_ver": act_ver,
        "hdr_admin": {"Authorization": f"Bearer {token_admin}"},
        "hdr_mgr1": {"Authorization": f"Bearer {token_mgr1}"},
    }


def test_workflow_rest_apis_lifecycle_rbac_and_cancel(
    client: TestClient, db_session: Session
) -> None:
    env = _setup_org_and_users(db_session)

    # 1. Unauthenticated -> 401
    r_unauth = client.get("/api/v1/workflows")
    assert r_unauth.status_code == 401

    # 2. Manager is forbidden from all Activity Builder / workflow endpoints -> 403
    draft_payload = {
        "workflow_key": "wf_api_test",
        "store_id": str(env["s1"].id),
        "steps_spec_json": [
            {
                "step_key": "check_inv",
                "step_type": "capability",
                "capability_key": "internal.wms.list_inventory",
                "depends_on": [],
                "input_mapping": {"low_stock_only": True},
            },
            {
                "step_key": "cond_step",
                "step_type": "condition",
                "depends_on": ["check_inv"],
                "condition": "1 == 1",
            },
        ],
        "max_parallel_steps": 2,
        "activity_version_id": str(env["act_ver"].id),
    }
    assert client.get("/api/v1/workflows", headers=env["hdr_mgr1"]).status_code == 403
    assert client.get("/api/v1/workflows/capabilities", headers=env["hdr_mgr1"]).status_code == 403
    assert (
        client.post("/api/v1/workflows", json=draft_payload, headers=env["hdr_mgr1"]).status_code
        == 403
    )
    assert client.get("/api/v1/workflows/triggers", headers=env["hdr_mgr1"]).status_code == 403

    # 3. Administrator creates draft workflow for Store 1 -> 201
    r_create = client.post("/api/v1/workflows", json=draft_payload, headers=env["hdr_admin"])
    assert r_create.status_code == 201
    wf_id = r_create.json()["id"]
    assert r_create.json()["status"] == "draft"

    # 4. Validate & Publish (Administrator)
    r_val = client.post(f"/api/v1/workflows/{wf_id}/validate", headers=env["hdr_admin"])
    assert r_val.status_code == 200
    assert r_val.json()["is_valid"] is True

    r_pub = client.post(f"/api/v1/workflows/{wf_id}/publish", headers=env["hdr_admin"])
    assert r_pub.status_code == 200
    assert r_pub.json()["status"] == "published"

    # 5. Trigger CRUD & Manager RBAC
    r_trig_bad = client.post(
        "/api/v1/workflows/triggers",
        json={
            "activity_definition_id": str(env["act"].id),
            "workflow_definition_id": wf_id,
            "trigger_type": "schedule",
            "store_id": str(env["s2"].id),
            "schedule_cron": "0 6 * * *",
        },
        headers=env["hdr_mgr1"],
    )
    assert r_trig_bad.status_code == 403

    r_trig = client.post(
        "/api/v1/workflows/triggers",
        json={
            "activity_definition_id": str(env["act"].id),
            "workflow_definition_id": wf_id,
            "trigger_type": "schedule",
            "store_id": str(env["s1"].id),
            "schedule_cron": "0 6 * * *",
        },
        headers=env["hdr_admin"],
    )
    assert r_trig.status_code == 201
    trig_id = r_trig.json()["id"]

    # Disable & re-enable trigger
    r_dis_trig = client.post(
        f"/api/v1/workflows/triggers/{trig_id}/disable", headers=env["hdr_admin"]
    )
    assert r_dis_trig.status_code == 200
    r_en_trig = client.post(
        f"/api/v1/workflows/triggers/{trig_id}/enable", headers=env["hdr_admin"]
    )
    assert r_en_trig.status_code == 200

    # 6. Manual Run + Idempotency + Detail + Cancel
    run_req = {
        "store_id": str(env["s1"].id),
        "idempotency_key": "manual-req-1",
        "concurrency_key": "conc-1",
    }
    r_run1 = client.post(f"/api/v1/workflows/{wf_id}/run", json=run_req, headers=env["hdr_admin"])
    assert r_run1.status_code == 201
    assert r_run1.json()["deduplicated"] is False
    exe_id = r_run1.json()["execution"]["id"]
    assert r_run1.json()["execution"]["triggered_by_user_id"] == str(env["admin"].id)

    # Duplicate idempotency_key returns existing execution
    r_run2 = client.post(f"/api/v1/workflows/{wf_id}/run", json=run_req, headers=env["hdr_admin"])
    assert r_run2.status_code == 201
    assert r_run2.json()["deduplicated"] is True
    assert r_run2.json()["execution"]["id"] == exe_id

    # Concurrency conflict with different idempotency_key
    r_conc = client.post(
        f"/api/v1/workflows/{wf_id}/run",
        json={
            "store_id": str(env["s1"].id),
            "idempotency_key": "manual-req-2",
            "concurrency_key": "conc-1",
        },
        headers=env["hdr_admin"],
    )
    assert r_conc.status_code == 409

    # Execution detail & step detail
    r_det = client.get(f"/api/v1/workflows/executions/{exe_id}", headers=env["hdr_admin"])
    assert r_det.status_code == 200
    steps = r_det.json()["steps"]
    assert len(steps) == 2

    step_id = steps[0]["id"]
    r_step = client.get(
        f"/api/v1/workflows/executions/{exe_id}/steps/{step_id}", headers=env["hdr_admin"]
    )
    assert r_step.status_code == 200

    # Cancel execution
    r_cancel = client.post(
        f"/api/v1/workflows/executions/{exe_id}/cancel",
        json={"reason": "Testing cancel"},
        headers=env["hdr_admin"],
    )
    assert r_cancel.status_code == 200
    assert r_cancel.json()["status"] == "cancelled"

    # Disable workflow
    r_dis = client.post(f"/api/v1/workflows/{wf_id}/disable", headers=env["hdr_admin"])
    assert r_dis.status_code == 200
    assert r_dis.json()["status"] == "disabled"


def test_scheduler_tick_simulated_clock_concurrency_and_event_dispatch(
    test_database_url: str | None,
) -> None:
    if not test_database_url:
        pytest.skip("TEST_DATABASE_URL not set.")

    engine = create_engine(test_database_url, pool_pre_ping=True)
    SessionMaker = sessionmaker(
        bind=engine, autoflush=False, autocommit=False, expire_on_commit=False
    )
    db = SessionMaker()
    try:
        org = Organization(code=f"SCH-{uuid.uuid4().hex[:6]}", name="Sched Org")
        db.add(org)
        db.flush()
        s1 = Store(organization_id=org.id, code="S1", name="Store 1", timezone="UTC")
        db.add(s1)
        db.flush()

        sim_now = datetime(2026, 6, 1, 6, 5, tzinfo=UTC)
        db.add(SimulatedClock(store_id=s1.id, current_sim_time=sim_now))

        act = ActivityDefinition(
            organization_id=org.id,
            store_id=s1.id,
            activity_code=f"act-{uuid.uuid4().hex[:6]}",
            name="Sched Activity",
            department="inventory",
            activity_kind="autonomous",
            creation_source="api",
            status="published",
        )
        db.add(act)
        db.flush()

        wf = WorkflowDefinition(
            organization_id=org.id,
            store_id=s1.id,
            workflow_key="wf_sched_test",
            version_number=1,
            status="published",
            steps_spec_json=[
                {
                    "step_key": "c1",
                    "step_type": "condition",
                    "depends_on": [],
                    "condition": "1 == 1",
                }
            ],
            retry_policy_json={},
            max_parallel_steps=2,
            spec_hash="c" * 64,
        )
        db.add(wf)
        db.flush()

        due_time = datetime(2026, 6, 1, 6, 0, tzinfo=UTC)
        sched_trig = WorkflowTrigger(
            organization_id=org.id,
            store_id=s1.id,
            activity_definition_id=act.id,
            workflow_definition_id=wf.id,
            trigger_type="schedule",
            is_enabled=True,
            schedule_cron="0 6 * * *",
            schedule_clock_mode="simulated",
            cooldown_seconds=60,
            next_fire_at=due_time,
        )
        evt_trig = WorkflowTrigger(
            organization_id=org.id,
            store_id=s1.id,
            activity_definition_id=act.id,
            workflow_definition_id=wf.id,
            trigger_type="business_event",
            is_enabled=True,
            event_type="inventory.below_reorder",
            event_filter_json={"department": "dairy"},
            cooldown_seconds=0,
        )
        db.add_all([sched_trig, evt_trig])
        db.commit()

        # 1. Scheduler tick fires due trigger once
        sched_svc = WorkflowSchedulerService()
        fired = sched_svc.run_tick(db, now=sim_now)
        assert fired == 1

        # Second tick immediately after does NOT re-fire (next_fire_at advanced to next day)
        fired_again = sched_svc.run_tick(db, now=sim_now + timedelta(seconds=5))
        assert fired_again == 0

        # 2. Business event dispatch: non-matching filter -> 0, matching -> 1, duplicate -> 0
        disp = WorkflowEventDispatcher(db)
        exes_no = disp.dispatch_event(
            organization_id=org.id,
            store_id=s1.id,
            event_type="inventory.below_reorder",
            source_event_id="ev-1",
            payload={"department": "bakery"},
        )
        assert len(exes_no) == 0

        exes_yes = disp.dispatch_event(
            organization_id=org.id,
            store_id=s1.id,
            event_type="inventory.below_reorder",
            source_event_id="ev-2",
            payload={"department": "dairy", "organization_id": "spoofed"},
        )
        assert len(exes_yes) == 1
        assert exes_yes[0].input_context_json["event"] == {"department": "dairy"}

        exes_dup = disp.dispatch_event(
            organization_id=org.id,
            store_id=s1.id,
            event_type="inventory.below_reorder",
            source_event_id="ev-2",
            payload={"department": "dairy"},
        )
        assert len(exes_dup) == 0
        db.commit()

        total_exes = db.query(WorkflowExecution).filter_by(organization_id=org.id).count()
        assert total_exes == 2
    finally:
        db.close()
        engine.dispose()
        from conftest import _truncate_test_database

        _truncate_test_database(test_database_url)

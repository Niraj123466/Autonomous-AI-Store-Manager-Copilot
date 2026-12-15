"""Integration tests for Simulated HR & Task/Service Desk (US3 & US4) using isolated fixtures."""

from datetime import UTC, date, datetime

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.hr import ShiftCoverageRequirement

from .helpers_sim import (
    create_isolated_store_context,
    login_headers,
    unique_suffix,
)


def test_hr_shifts_coverage_and_task_desk_lifecycles(
    client: TestClient, db_session: Session
) -> None:
    ctx = create_isolated_store_context(db_session, suffix=unique_suffix())
    store = ctx["store"]
    emp1 = ctx["emp1"]
    emp2 = ctx["emp2"]  # inactive
    headers = login_headers(client, ctx["manager"].email, ctx["password"])  # type: ignore[attr-defined]

    # Seed a coverage requirement for 2 Cashiers on 2026-12-16
    req = ShiftCoverageRequirement(
        store_id=store.id,  # type: ignore[attr-defined]
        shift_date=date(2026, 12, 16),
        window_start=datetime(2026, 12, 16, 8, 0, tzinfo=UTC),
        window_end=datetime(2026, 12, 16, 16, 0, tzinfo=UTC),
        role_required="Cashier",
        required_count=2,
    )
    db_session.add(req)
    db_session.commit()

    # Schedule active employee emp1
    sh_resp = client.post(
        f"/api/v1/sim/stores/{store.id}/hr/shifts",  # type: ignore[attr-defined]
        headers=headers,
        json={
            "employee_id": str(emp1.id),  # type: ignore[attr-defined]
            "shift_date": "2026-12-16",
            "start_time": "2026-12-16T08:00:00Z",
            "end_time": "2026-12-16T16:00:00Z",
            "role_required": "Cashier",
        },
    )
    assert sh_resp.status_code == 201

    # Inactive employee shift rejected
    bad_sh = client.post(
        f"/api/v1/sim/stores/{store.id}/hr/shifts",  # type: ignore[attr-defined]
        headers=headers,
        json={
            "employee_id": str(emp2.id),  # type: ignore[attr-defined]
            "shift_date": "2026-12-16",
            "start_time": "2026-12-16T08:00:00Z",
            "end_time": "2026-12-16T16:00:00Z",
            "role_required": "Stocker",
        },
    )
    assert bad_sh.status_code == 409
    assert bad_sh.json()["error"]["code"] == "INACTIVE_EMPLOYEE"

    # Coverage shows shortfall of 1 (required 2, scheduled 1)
    cov_resp = client.get(
        f"/api/v1/sim/stores/{store.id}/hr/coverage?shift_date=2026-12-16",  # type: ignore[attr-defined]
        headers=headers,
    )
    assert cov_resp.status_code == 200
    assert cov_resp.json()[0]["shortfall"] == 1

    # Task & Service Desk: create task, escalate, create complaint & linked ticket
    task_resp = client.post(
        f"/api/v1/sim/stores/{store.id}/desk/tasks",  # type: ignore[attr-defined]
        headers=headers,
        json={
            "task_ref": "TSK-001",
            "title": "Restock milk",
            "description": "Move milk to shelf",
            "priority": "high",
            "due_at": "2026-12-16T10:00:00Z",
            "assigned_employee_id": str(emp1.id),  # type: ignore[attr-defined]
        },
    )
    assert task_resp.status_code == 201
    task_id = task_resp.json()["id"]

    esc_resp = client.patch(
        f"/api/v1/sim/stores/{store.id}/desk/tasks/{task_id}",  # type: ignore[attr-defined]
        headers=headers,
        json={"status": "in_progress", "escalate": True},
    )
    assert esc_resp.status_code == 200
    assert esc_resp.json()["escalation_level"] == 1
    assert esc_resp.json()["status"] == "in_progress"

    comp_resp = client.post(
        f"/api/v1/sim/stores/{store.id}/desk/complaints",  # type: ignore[attr-defined]
        headers=headers,
        json={
            "complaint_ref": "CMP-001",
            "category": "quality",
            "description": "Damaged carton",
            "severity": "high",
        },
    )
    assert comp_resp.status_code == 201
    comp_id = comp_resp.json()["id"]

    tkt_resp = client.post(
        f"/api/v1/sim/stores/{store.id}/desk/tickets",  # type: ignore[attr-defined]
        headers=headers,
        json={
            "ticket_ref": "TKT-001",
            "title": "Resolve damaged carton complaint",
            "priority": "high",
            "assigned_queue": "customer_service",
            "sla_due_at": "2026-12-16T12:00:00Z",
            "complaint_id": comp_id,
        },
    )
    assert tkt_resp.status_code == 201
    assert tkt_resp.json()["complaint_id"] == comp_id

"""Unit tests for deterministic Feature 006 business rules (T009, T014, T019, T023)."""

import uuid
from datetime import UTC, datetime, timedelta

from app.schemas.autonomous_execution import (
    ComplaintsPolicy,
    OverdueTasksPolicy,
    PurchasingPolicy,
    ReplenishmentPolicy,
    TransferPolicy,
)
from app.services.autonomous_rule_engine import (
    compute_aut_11_replenishment,
    compute_aut_12_purchase,
    compute_aut_13_transfer,
    compute_aut_22_ticket,
    compute_aut_30_action,
)


def test_aut_11_replenishment_rules() -> None:
    wh = uuid.uuid4()
    emp = uuid.uuid4()
    now = datetime(2026, 12, 17, 10, 0, tzinfo=UTC)
    policy = ReplenishmentPolicy(shelf_min_qty=5, shelf_target_qty=20, cooldown_minutes=60)

    res = compute_aut_11_replenishment(
        balances=[{"warehouse_id": wh, "shelf_quantity": 2, "backroom_quantity": 30}],
        active_employees=[{"id": emp, "is_active": True}],
        policy=policy,
        recent_completed_at=None,
        sim_now=now,
    )
    assert res.eligible is True
    assert res.quantity == 18
    assert res.assigned_employee_id == emp

    # Cooldown blocks duplicate replenishment
    res_cool = compute_aut_11_replenishment(
        balances=[{"warehouse_id": wh, "shelf_quantity": 2, "backroom_quantity": 30}],
        active_employees=[{"id": emp, "is_active": True}],
        policy=policy,
        recent_completed_at=now - timedelta(minutes=15),
        sim_now=now,
    )
    assert res_cool.eligible is False
    assert res_cool.reason == "cooldown_active"

    # Missing active employee -> blocked
    res_no_emp = compute_aut_11_replenishment(
        balances=[{"warehouse_id": wh, "shelf_quantity": 2, "backroom_quantity": 30}],
        active_employees=[],
        policy=policy,
        recent_completed_at=None,
        sim_now=now,
    )
    assert res_no_emp.eligible is False
    assert res_no_emp.reason == "no_eligible_active_employee"


def test_aut_13_and_aut_12_precedence_rules() -> None:
    wh1, wh2 = uuid.uuid4(), uuid.uuid4()
    t_pol = TransferPolicy(dest_min_qty=10, dest_target_qty=25, src_safety_buffer=15)
    p_pol = PurchasingPolicy(target_multiplier=2, min_order_qty=10)

    tr = compute_aut_13_transfer(
        balances=[
            {"warehouse_id": wh1, "available_quantity": 4, "backroom_quantity": 2},
            {"warehouse_id": wh2, "available_quantity": 50, "backroom_quantity": 45},
        ],
        policy=t_pol,
    )
    assert tr.eligible is True
    assert tr.from_warehouse_id == wh2
    assert tr.to_warehouse_id == wh1
    assert tr.quantity == 21

    # AUT-12 deferred while AUT-13 active
    pr_deferred = compute_aut_12_purchase(
        total_available=5, reorder_level=15, policy=p_pol, has_active_aut13=True
    )
    assert pr_deferred.eligible is False
    assert pr_deferred.reason == "deferred_to_active_aut_13"

    # AUT-12 eligible when no active AUT-13
    pr = compute_aut_12_purchase(
        total_available=5, reorder_level=15, policy=p_pol, has_active_aut13=False
    )
    assert pr.eligible is True
    assert pr.quantity == 25


def test_aut_22_complaint_prioritization() -> None:
    now = datetime(2026, 12, 17, 10, 0, tzinfo=UTC)
    decision = compute_aut_22_ticket(
        severity="critical",
        reported_at=now,
        policy=ComplaintsPolicy(),
    )
    assert decision.priority == "critical"
    assert decision.assigned_queue == "customer_service"
    assert decision.sla_due_at == now + timedelta(hours=4)


def test_aut_30_reminder_escalation_cooldown_and_cap() -> None:
    due = datetime(2026, 12, 17, 8, 0, tzinfo=UTC)
    pol = OverdueTasksPolicy(
        reminder_after_minutes=30,
        reminder_cooldown_minutes=60,
        escalate_after_minutes=120,
        escalation_cooldown_minutes=120,
        max_escalation_level=2,
    )

    rem = compute_aut_30_action(
        due_at=due,
        sim_now=due + timedelta(minutes=45),
        current_escalation_level=0,
        has_active_assignee=True,
        last_reminder_at=None,
        last_escalation_at=None,
        policy=pol,
    )
    assert rem.action == "reminder"
    assert rem.recipient_type == "employee"

    # Unassigned task escalates directly to manager
    unassigned = compute_aut_30_action(
        due_at=due,
        sim_now=due + timedelta(minutes=45),
        current_escalation_level=0,
        has_active_assignee=False,
        last_reminder_at=None,
        last_escalation_at=None,
        policy=pol,
    )
    assert unassigned.action == "escalation"
    assert unassigned.recipient_type == "manager"
    assert unassigned.reason == "missing_assignee"

    # Escalation cap stops over-escalation
    capped = compute_aut_30_action(
        due_at=due,
        sim_now=due + timedelta(minutes=300),
        current_escalation_level=2,
        has_active_assignee=True,
        last_reminder_at=None,
        last_escalation_at=due + timedelta(minutes=150),
        policy=pol,
    )
    assert capped.action == "none"
    assert capped.reason == "max_escalation_level_reached"


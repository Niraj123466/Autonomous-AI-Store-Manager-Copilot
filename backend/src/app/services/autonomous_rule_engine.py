"""Pure deterministic business rules for Feature 006 (AUT-11, AUT-12, AUT-13, AUT-22, AUT-30)."""

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from app.schemas.autonomous_execution import (
    ComplaintsPolicy,
    OverdueTasksPolicy,
    PurchasingPolicy,
    ReplenishmentPolicy,
    TransferPolicy,
)


@dataclass(frozen=True)
class ReplenishmentDecision:
    eligible: bool
    reason: str
    warehouse_id: uuid.UUID | None = None
    quantity: int = 0
    assigned_employee_id: uuid.UUID | None = None


@dataclass(frozen=True)
class TransferDecision:
    eligible: bool
    reason: str
    from_warehouse_id: uuid.UUID | None = None
    to_warehouse_id: uuid.UUID | None = None
    quantity: int = 0


@dataclass(frozen=True)
class PurchasingDecision:
    eligible: bool
    reason: str
    quantity: int = 0


@dataclass(frozen=True)
class ComplaintTicketDecision:
    priority: str
    assigned_queue: str
    sla_due_at: datetime


@dataclass(frozen=True)
class OverdueTaskDecision:
    action: str  # 'none' | 'reminder' | 'escalation'
    reason: str
    new_escalation_level: int = 0
    recipient_type: str | None = None  # 'employee' | 'manager'


def compute_aut_11_replenishment(
    *,
    balances: list[dict[str, Any]],
    active_employees: list[dict[str, Any]],
    policy: ReplenishmentPolicy,
    recent_completed_at: datetime | None,
    sim_now: datetime,
) -> ReplenishmentDecision:
    """AUT-11 (A): Compute deterministic shelf replenishment quantity and eligible employee."""
    if recent_completed_at is not None:
        cooldown_until = recent_completed_at + timedelta(minutes=policy.cooldown_minutes)
        if sim_now < cooldown_until:
            return ReplenishmentDecision(eligible=False, reason="cooldown_active")

    eligible_emp = next(
        (e for e in active_employees if e.get("is_active", True)),
        None,
    )
    if eligible_emp is None:
        return ReplenishmentDecision(eligible=False, reason="no_eligible_active_employee")

    # Prefer a warehouse with low shelf stock and available backroom above reserve
    for bal in sorted(balances, key=lambda b: str(b["warehouse_id"])):
        shelf = int(bal["shelf_quantity"])
        backroom = int(bal["backroom_quantity"])
        reserved = int(bal.get("reserved_quantity", 0))
        usable_backroom = max(0, backroom - reserved - policy.backroom_min_reserve)
        if shelf <= policy.shelf_min_qty and usable_backroom > 0:
            needed = max(1, policy.shelf_target_qty - shelf)
            qty = min(needed, usable_backroom)
            if qty > 0:
                return ReplenishmentDecision(
                    eligible=True,
                    reason="shelf_below_threshold_backroom_available",
                    warehouse_id=uuid.UUID(str(bal["warehouse_id"])),
                    quantity=qty,
                    assigned_employee_id=uuid.UUID(str(eligible_emp["id"])),
                )

    return ReplenishmentDecision(eligible=False, reason="insufficient_backroom_or_shelf_ok")


def compute_aut_13_transfer(
    *,
    balances: list[dict[str, Any]],
    policy: TransferPolicy,
) -> TransferDecision:
    """AUT-13 (H): Check if one warehouse has shortage while another holds surplus."""
    if len(balances) < 2:
        return TransferDecision(eligible=False, reason="single_warehouse_only")

    shortages = [
        b for b in balances if int(b["available_quantity"]) <= policy.dest_min_qty
    ]
    surpluses = [
        b
        for b in balances
        if (int(b["backroom_quantity"]) - int(b.get("reserved_quantity", 0)))
        > policy.src_safety_buffer
    ]
    if not shortages or not surpluses:
        return TransferDecision(eligible=False, reason="no_feasible_surplus_transfer")

    dest = min(shortages, key=lambda b: (int(b["available_quantity"]), str(b["warehouse_id"])))
    src = max(
        surpluses,
        key=lambda b: (
            int(b["backroom_quantity"]) - int(b.get("reserved_quantity", 0)),
            str(b["warehouse_id"]),
        ),
    )
    if src["warehouse_id"] == dest["warehouse_id"]:
        return TransferDecision(eligible=False, reason="no_distinct_surplus_warehouse")

    dest_need = max(1, policy.dest_target_qty - int(dest["available_quantity"]))
    src_surplus = (
        int(src["backroom_quantity"])
        - int(src.get("reserved_quantity", 0))
        - policy.src_safety_buffer
    )
    qty = min(dest_need, src_surplus)
    if qty < policy.min_transfer_qty:
        return TransferDecision(eligible=False, reason="surplus_below_min_transfer_qty")

    return TransferDecision(
        eligible=True,
        reason="local_shortage_with_warehouse_surplus",
        from_warehouse_id=uuid.UUID(str(src["warehouse_id"])),
        to_warehouse_id=uuid.UUID(str(dest["warehouse_id"])),
        quantity=qty,
    )


def compute_aut_12_purchase(
    *,
    total_available: int,
    reorder_level: int,
    policy: PurchasingPolicy,
    has_active_aut13: bool,
) -> PurchasingDecision:
    """AUT-12 (H): Compute purchase requisition quantity with AUT-13-before-AUT-12 precedence."""
    if has_active_aut13:
        return PurchasingDecision(eligible=False, reason="deferred_to_active_aut_13")
    if total_available > reorder_level:
        return PurchasingDecision(eligible=False, reason="total_stock_above_reorder")

    target = max(reorder_level * policy.target_multiplier, reorder_level + policy.min_order_qty)
    qty = max(policy.min_order_qty, target - max(0, total_available))
    return PurchasingDecision(
        eligible=True,
        reason=f"total_available ({total_available}) <= reorder_level ({reorder_level})",
        quantity=qty,
    )


def compute_aut_22_ticket(
    *,
    severity: str,
    reported_at: datetime,
    policy: ComplaintsPolicy,
) -> ComplaintTicketDecision:
    """AUT-22 (A): Deterministically map complaint severity to ticket priority and SLA."""
    priority = policy.severity_priority.get(severity, "medium")
    hours = policy.sla_hours.get(priority, 24)
    return ComplaintTicketDecision(
        priority=priority,
        assigned_queue=policy.default_queue,
        sla_due_at=reported_at + timedelta(hours=hours),
    )


def compute_aut_30_action(
    *,
    due_at: datetime,
    sim_now: datetime,
    current_escalation_level: int,
    has_active_assignee: bool,
    last_reminder_at: datetime | None,
    last_escalation_at: datetime | None,
    policy: OverdueTasksPolicy,
) -> OverdueTaskDecision:
    """AUT-30 (A): Determine reminder or escalation eligibility against SLA and cooldowns."""
    overdue_minutes = (sim_now - due_at).total_seconds() / 60.0
    if overdue_minutes < policy.reminder_after_minutes:
        return OverdueTaskDecision(action="none", reason="within_grace_period")

    # Check escalation SLA first
    if overdue_minutes >= policy.escalate_after_minutes:
        if current_escalation_level >= policy.max_escalation_level:
            return OverdueTaskDecision(action="none", reason="max_escalation_level_reached")
        if last_escalation_at is not None and (
            sim_now < last_escalation_at + timedelta(minutes=policy.escalation_cooldown_minutes)
        ):
            return OverdueTaskDecision(action="none", reason="escalation_cooldown_active")
        return OverdueTaskDecision(
            action="escalation",
            reason="overdue_past_escalation_sla",
            new_escalation_level=current_escalation_level + 1,
            recipient_type="manager",
        )

    # Otherwise check reminder SLA
    if not has_active_assignee:
        if current_escalation_level >= policy.max_escalation_level:
            return OverdueTaskDecision(action="none", reason="max_escalation_level_reached")
        if last_escalation_at is not None and (
            sim_now < last_escalation_at + timedelta(minutes=policy.escalation_cooldown_minutes)
        ):
            return OverdueTaskDecision(action="none", reason="escalation_cooldown_active")
        return OverdueTaskDecision(
            action="escalation",
            reason="missing_assignee",
            new_escalation_level=current_escalation_level + 1,
            recipient_type="manager",
        )

    if last_reminder_at is not None and (
        sim_now < last_reminder_at + timedelta(minutes=policy.reminder_cooldown_minutes)
    ):
        return OverdueTaskDecision(action="none", reason="reminder_cooldown_active")

    return OverdueTaskDecision(
        action="reminder",
        reason="overdue_past_reminder_sla",
        new_escalation_level=current_escalation_level,
        recipient_type="employee",
    )

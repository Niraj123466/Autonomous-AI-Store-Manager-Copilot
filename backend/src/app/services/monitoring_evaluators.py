"""Pure deterministic evaluators for MON-01, MON-05, MON-07, and MON-09."""

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.simulated.erp_adapter import SimulatedERPAdapter
from app.adapters.simulated.hr_adapter import SimulatedHRAdapter
from app.adapters.simulated.pos_adapter import SimulatedPOSAdapter
from app.adapters.simulated.wms_adapter import SimulatedWMSAdapter
from app.models.pos import POSTransaction, SalesTarget
from app.models.sales_record import SalesRecord
from app.models.sku import SKU
from app.models.store import Store
from app.repositories.monitoring_repository import DetectedFindingInput
from app.schemas.monitoring import (
    SalesShortfallPolicy,
    ShiftCoveragePolicy,
    StockLevelsPolicy,
    SupplyRiskPolicy,
)


@dataclass
class ActivityEvaluationResult:
    """Outcome of evaluating a single monitoring activity."""

    activity_id: str
    status: str  # 'completed' | 'blocked' | 'failed'
    detections: list[DetectedFindingInput] = field(default_factory=list)
    error: str | None = None

    @property
    def active_dedup_keys(self) -> set[str]:
        return {d.dedup_key for d in self.detections}


def _store_zone(store: Store) -> ZoneInfo:
    try:
        return ZoneInfo(store.timezone)
    except ZoneInfoNotFoundError as exc:
        raise ValueError(f"Invalid store timezone '{store.timezone}'.") from exc


def evaluate_mon_01(
    db: Session,
    *,
    store: Store,
    sim_now: datetime,
    policy: SalesShortfallPolicy,
) -> ActivityEvaluationResult:
    """MON-01: Compare daily sales against target and flag significant shortfalls."""
    tz = _store_zone(store)
    sim_local = sim_now.astimezone(tz)

    if policy.mode == "full_day":
        eval_date = sim_local.date() - timedelta(days=1)
        elapsed_fraction = 1.0
    else:
        eval_date = sim_local.date()
        open_dt = datetime.combine(
            eval_date, time(policy.operating_start_hour, 0), tzinfo=tz
        )
        if policy.operating_end_hour == 24:
            close_dt = datetime.combine(
                eval_date + timedelta(days=1), time(0, 0), tzinfo=tz
            )
        else:
            close_dt = datetime.combine(
                eval_date, time(policy.operating_end_hour, 0), tzinfo=tz
            )

        if sim_local <= open_dt:
            return ActivityEvaluationResult(activity_id="MON-01", status="completed")

        total_seconds = (close_dt.astimezone(UTC) - open_dt.astimezone(UTC)).total_seconds()
        if sim_local >= close_dt:
            elapsed_seconds = total_seconds
        else:
            elapsed_seconds = (sim_local.astimezone(UTC) - open_dt.astimezone(UTC)).total_seconds()

        elapsed_hours = elapsed_seconds / 3600.0
        if elapsed_hours < policy.min_elapsed_hours:
            return ActivityEvaluationResult(activity_id="MON-01", status="completed")
        elapsed_fraction = min(1.0, max(0.0, elapsed_seconds / total_seconds))

    target_row = db.scalar(
        select(SalesTarget).where(
            SalesTarget.store_id == store.id,
            SalesTarget.target_date == eval_date,
        )
    )
    if target_row is None or target_row.target_amount <= Decimal("0.00"):
        return ActivityEvaluationResult(
            activity_id="MON-01",
            status="blocked",
            error=f"missing_sales_target:{eval_date.isoformat()}",
        )

    # Aggregate net sales in Store.timezone for eval_date up to sim_now
    gross = Decimal("0.00")
    returns = Decimal("0.00")

    hist_rows = db.scalars(
        select(SalesRecord).where(
            SalesRecord.store_id == store.id,
            SalesRecord.sale_date == eval_date,
        )
    ).all()
    for hr in hist_rows:
        gross += hr.total_amount

    pos_adapter = SimulatedPOSAdapter(db)
    _ = pos_adapter  # Adapter boundary acknowledged; query timezone-bounded POS transactions
    day_start_utc = datetime.combine(eval_date, time(0, 0), tzinfo=tz).astimezone(UTC)
    day_end_utc = min(
        sim_now.astimezone(UTC),
        datetime.combine(eval_date + timedelta(days=1), time(0, 0), tzinfo=tz).astimezone(UTC),
    )
    txs = db.scalars(
        select(POSTransaction).where(
            POSTransaction.store_id == store.id,
            POSTransaction.occurred_at >= day_start_utc,
            POSTransaction.occurred_at < day_end_utc,
        )
    ).all()
    for tx in txs:
        if tx.transaction_type == "sale":
            gross += tx.total_amount
        else:
            returns += tx.total_amount

    net_sales = gross - returns
    effective_target = (
        target_row.target_amount * Decimal(str(round(elapsed_fraction, 6)))
    ).quantize(Decimal("0.01"))
    if effective_target <= Decimal("0.00") or net_sales >= effective_target:
        return ActivityEvaluationResult(activity_id="MON-01", status="completed")

    shortfall_amount = (effective_target - net_sales).quantize(Decimal("0.01"))
    shortfall_pct = float(
        ((shortfall_amount / effective_target) * Decimal("100")).quantize(Decimal("0.01"))
    )
    if shortfall_pct < policy.shortfall_threshold_pct:
        return ActivityEvaluationResult(activity_id="MON-01", status="completed")

    if shortfall_pct >= policy.critical_severity_pct:
        severity = "critical"
    elif shortfall_pct >= policy.high_severity_pct:
        severity = "high"
    else:
        severity = "medium"

    dedup_key = f"MON-01:store:{store.id}:{eval_date.isoformat()}"
    finding = DetectedFindingInput(
        activity_id="MON-01",
        dedup_key=dedup_key,
        target_entity_type="sales_day",
        target_entity_id=eval_date.isoformat(),
        severity=severity,
        title=(
            f"Daily sales shortfall on {eval_date.isoformat()} "
            f"({shortfall_pct:.1f}% below target)"
        ),
        business_impact=(
            f"Net sales of {net_sales} are {shortfall_amount} ({shortfall_pct:.2f}%) below "
            f"the {policy.mode} target of {effective_target}."
        ),
        evidence_json={
            "evaluation_date": eval_date.isoformat(),
            "mode": policy.mode,
            "store_timezone": store.timezone,
            "elapsed_fraction": round(elapsed_fraction, 4),
            "gross_sales": str(gross),
            "returns": str(returns),
            "net_sales": str(net_sales),
            "daily_target": str(target_row.target_amount),
            "effective_target": str(effective_target),
            "shortfall_amount": str(shortfall_amount),
            "shortfall_pct": shortfall_pct,
            "threshold_pct": policy.shortfall_threshold_pct,
        },
        recommended_actions_json=[
            {
                "action": "review_top_category_sales",
                "description": (
                    "Review category and SKU sales drivers in POS and inspect shelf availability."
                ),
            }
        ],
    )
    return ActivityEvaluationResult(
        activity_id="MON-01",
        status="completed",
        detections=[finding],
    )


def evaluate_mon_05(
    db: Session,
    *,
    store: Store,
    policy: StockLevelsPolicy,
) -> ActivityEvaluationResult:
    """MON-05: Detect out-of-stock and below-reorder-level products."""
    skus = list(db.scalars(select(SKU).where(SKU.store_id == store.id)).all())
    if not skus:
        return ActivityEvaluationResult(
            activity_id="MON-05", status="blocked", error="no_active_skus"
        )

    wms = SimulatedWMSAdapter(db)
    balances = wms.list_inventory(store_id=store.id)
    by_sku: dict[uuid.UUID, list[dict[str, Any]]] = {}
    for bal in balances:
        by_sku.setdefault(bal["sku_id"], []).append(bal)

    detections: list[DetectedFindingInput] = []
    for sku in skus:
        sku_bals = by_sku.get(sku.id, [])
        total_available = sum(int(b["available_quantity"]) for b in sku_bals)
        total_shelf = sum(int(b["shelf_quantity"]) for b in sku_bals)
        total_backroom = sum(int(b["backroom_quantity"]) for b in sku_bals)

        if total_available <= 0:
            detections.append(
                DetectedFindingInput(
                    activity_id="MON-05",
                    dedup_key=f"MON-05:sku:{sku.id}:total",
                    target_entity_type="sku_inventory",
                    target_entity_id=str(sku.id),
                    severity=policy.out_of_stock_severity,
                    title=f"Out of stock: {sku.sku_code} ({sku.name})",
                    business_impact=(
                        f"Total available stock for {sku.sku_code} is {total_available} "
                        f"(reorder level: {sku.reorder_level}). Immediate lost-sales risk."
                    ),
                    evidence_json={
                        "sku_id": str(sku.id),
                        "sku_code": sku.sku_code,
                        "sku_name": sku.name,
                        "condition": "out_of_stock",
                        "total_available": total_available,
                        "total_shelf": total_shelf,
                        "total_backroom": total_backroom,
                        "reorder_level": sku.reorder_level,
                        "warehouses": [
                            {
                                "warehouse_id": str(b["warehouse_id"]),
                                "available": b["available_quantity"],
                                "shelf": b["shelf_quantity"],
                                "backroom": b["backroom_quantity"],
                            }
                            for b in sku_bals
                        ]
                        if policy.include_warehouse_breakdown
                        else [],
                    },
                    recommended_actions_json=[
                        {
                            "action": "review_purchase_or_transfer",
                            "description": (
                                "Evaluate purchase requisition or inter-warehouse transfer."
                            ),
                        }
                    ],
                )
            )
            continue

        if total_available <= sku.reorder_level:
            detections.append(
                DetectedFindingInput(
                    activity_id="MON-05",
                    dedup_key=f"MON-05:sku:{sku.id}:total",
                    target_entity_type="sku_inventory",
                    target_entity_id=str(sku.id),
                    severity=policy.below_reorder_severity,
                    title=f"Below reorder level: {sku.sku_code} ({sku.name})",
                    business_impact=(
                        f"Total available stock ({total_available}) is at or below reorder level "
                        f"({sku.reorder_level})."
                    ),
                    evidence_json={
                        "sku_id": str(sku.id),
                        "sku_code": sku.sku_code,
                        "sku_name": sku.name,
                        "condition": "below_reorder",
                        "total_available": total_available,
                        "total_shelf": total_shelf,
                        "total_backroom": total_backroom,
                        "reorder_level": sku.reorder_level,
                    },
                    recommended_actions_json=[
                        {
                            "action": "prepare_replenishment_or_reorder",
                            "description": "Review reorder quantity with supplier lead time.",
                        }
                    ],
                )
            )

        if total_shelf <= 0 and total_backroom > 0:
            detections.append(
                DetectedFindingInput(
                    activity_id="MON-05",
                    dedup_key=f"MON-05:sku:{sku.id}:shelf",
                    target_entity_type="sku_inventory",
                    target_entity_id=str(sku.id),
                    severity=policy.shelf_low_severity,
                    title=f"Empty shelf with backroom stock: {sku.sku_code} ({sku.name})",
                    business_impact=(
                        f"Shelf quantity is {total_shelf} while {total_backroom} "
                        "units remain in backroom."
                    ),
                    evidence_json={
                        "sku_id": str(sku.id),
                        "sku_code": sku.sku_code,
                        "condition": "shelf_empty_backroom_available",
                        "total_shelf": total_shelf,
                        "total_backroom": total_backroom,
                        "total_available": total_available,
                    },
                    recommended_actions_json=[
                        {
                            "action": "replenish_shelf_from_backroom",
                            "description": (
                                "Assign shelf replenishment from available backroom stock."
                            ),
                        }
                    ],
                )
            )

    return ActivityEvaluationResult(
        activity_id="MON-05",
        status="completed",
        detections=detections,
    )


def evaluate_mon_07(
    db: Session,
    *,
    store: Store,
    sim_now: datetime,
    policy: SupplyRiskPolicy,
) -> ActivityEvaluationResult:
    """MON-07: Detect overdue deliveries and incoming supply risks."""
    erp = SimulatedERPAdapter(db)
    wms = SimulatedWMSAdapter(db)
    pos = erp.list_purchase_orders(store_id=store.id)
    skus = {s.id: s for s in db.scalars(select(SKU).where(SKU.store_id == store.id)).all()}

    available_by_sku: dict[uuid.UUID, int] = {}
    for bal in wms.list_inventory(store_id=store.id):
        sid = bal["sku_id"]
        available_by_sku[sid] = available_by_sku.get(sid, 0) + int(bal["available_quantity"])

    open_statuses = {"ordered", "in_transit", "partially_received"}
    open_pos = [po for po in pos if po["status"] in open_statuses]

    overdue_suppliers: set[uuid.UUID] = set()
    for po in open_pos:
        exp = po["expected_delivery_at"]
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=UTC)
        if exp < sim_now:
            overdue_suppliers.add(po["supplier_id"])

    lookahead_cutoff = sim_now + timedelta(hours=policy.risk_lookahead_hours)
    detections: list[DetectedFindingInput] = []

    for po in open_pos:
        exp = po["expected_delivery_at"]
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=UTC)
        sku = skus.get(po["sku_id"])
        sku_code = sku.sku_code if sku else str(po["sku_id"])
        sku_avail = available_by_sku.get(po["sku_id"], 0)
        reorder_lvl = sku.reorder_level if sku else 0

        if exp < sim_now:
            overdue_hours = round((sim_now - exp).total_seconds() / 3600.0, 2)
            if overdue_hours >= policy.overdue_critical_hours:
                severity = "critical"
            elif overdue_hours >= policy.overdue_high_hours:
                severity = "high"
            else:
                severity = "medium"

            detections.append(
                DetectedFindingInput(
                    activity_id="MON-07",
                    dedup_key=f"MON-07:po:{po['id']}",
                    target_entity_type="purchase_order",
                    target_entity_id=str(po["id"]),
                    severity=severity,
                    title=f"Overdue delivery: PO {po['po_number']} ({sku_code})",
                    business_impact=(
                        f"PO {po['po_number']} ({po['ordered_quantity']} units of {sku_code}) is "
                        f"{overdue_hours:.1f}h overdue (current available stock: {sku_avail})."
                    ),
                    evidence_json={
                        "po_id": str(po["id"]),
                        "po_number": po["po_number"],
                        "supplier_id": str(po["supplier_id"]),
                        "sku_id": str(po["sku_id"]),
                        "sku_code": sku_code,
                        "status": po["status"],
                        "ordered_quantity": po["ordered_quantity"],
                        "expected_delivery_at": exp.isoformat(),
                        "overdue_hours": overdue_hours,
                        "current_available_stock": sku_avail,
                    },
                    recommended_actions_json=[
                        {
                            "action": "follow_up_with_supplier",
                            "description": (
                                "Contact supplier for updated ETA and evaluate "
                                "contingency transfer."
                            ),
                        }
                    ],
                )
            )
        elif exp <= lookahead_cutoff and (
            sku_avail <= reorder_lvl or po["supplier_id"] in overdue_suppliers
        ):
            hours_until_due = round((exp - sim_now).total_seconds() / 3600.0, 2)
            risk_reasons: list[str] = []
            if sku_avail <= reorder_lvl:
                risk_reasons.append("sku_at_or_below_reorder")
            if po["supplier_id"] in overdue_suppliers:
                risk_reasons.append("supplier_has_overdue_orders")

            detections.append(
                DetectedFindingInput(
                    activity_id="MON-07",
                    dedup_key=f"MON-07:supply_risk:{po['id']}",
                    target_entity_type="purchase_order",
                    target_entity_id=str(po["id"]),
                    severity="high" if sku_avail <= 0 else "medium",
                    title=f"Incoming supply risk: PO {po['po_number']} ({sku_code})",
                    business_impact=(
                        f"PO {po['po_number']} due in {hours_until_due:.1f}h carries supply risk "
                        f"({', '.join(risk_reasons)})."
                    ),
                    evidence_json={
                        "po_id": str(po["id"]),
                        "po_number": po["po_number"],
                        "supplier_id": str(po["supplier_id"]),
                        "sku_id": str(po["sku_id"]),
                        "sku_code": sku_code,
                        "expected_delivery_at": exp.isoformat(),
                        "hours_until_due": hours_until_due,
                        "current_available_stock": sku_avail,
                        "reorder_level": reorder_lvl,
                        "risk_reasons": risk_reasons,
                    },
                    recommended_actions_json=[
                        {
                            "action": "confirm_inbound_delivery",
                            "description": (
                                "Confirm shipment tracking with supplier ahead of delivery window."
                            ),
                        }
                    ],
                )
            )

    return ActivityEvaluationResult(
        activity_id="MON-07",
        status="completed",
        detections=detections,
    )


def evaluate_mon_09(
    db: Session,
    *,
    store: Store,
    sim_now: datetime,
    policy: ShiftCoveragePolicy,
) -> ActivityEvaluationResult:
    """MON-09: Detect upcoming shifts with insufficient staff coverage."""
    tz = _store_zone(store)
    start_date = sim_now.astimezone(tz).date()
    hr = SimulatedHRAdapter(db)

    detections: list[DetectedFindingInput] = []
    for day_offset in range(policy.lookahead_days):
        shift_date = start_date + timedelta(days=day_offset)
        report = hr.get_coverage_report(store_id=store.id, shift_date=shift_date)
        for row in report:
            shortfall = int(row["shortfall"])
            if shortfall <= 0:
                continue
            required_count = int(row["required_count"])
            scheduled_count = int(row["scheduled_count"])
            deficit_ratio = shortfall / required_count if required_count > 0 else 1.0

            if deficit_ratio >= policy.critical_deficit_ratio or scheduled_count == 0:
                severity = "critical" if scheduled_count == 0 else "high"
            else:
                severity = "medium"

            role_req = str(row["role_required"])
            win_start = row["window_start"].isoformat()
            win_end = row["window_end"].isoformat()
            dedup_key = f"MON-09:shift:{shift_date.isoformat()}:{role_req}:{win_start}"

            detections.append(
                DetectedFindingInput(
                    activity_id="MON-09",
                    dedup_key=dedup_key,
                    target_entity_type="shift_window",
                    target_entity_id=f"{shift_date.isoformat()}:{role_req}:{win_start}",
                    severity=severity,
                    title=(
                        f"Understaffed {role_req} shift on {shift_date.isoformat()} "
                        f"({scheduled_count}/{required_count})"
                    ),
                    business_impact=(
                        f"Upcoming {role_req} window ({win_start} to {win_end}) is short "
                        f"{shortfall} staff member(s)."
                    ),
                    evidence_json={
                        "shift_date": shift_date.isoformat(),
                        "window_start": win_start,
                        "window_end": win_end,
                        "role_required": role_req,
                        "required_count": required_count,
                        "scheduled_count": scheduled_count,
                        "shortfall": shortfall,
                        "deficit_ratio": round(deficit_ratio, 4),
                    },
                    recommended_actions_json=[
                        {
                            "action": "check_employee_availability",
                            "description": (
                                "Review available staff for the shift window and adjust roster."
                            ),
                        }
                    ],
                )
            )

    return ActivityEvaluationResult(
        activity_id="MON-09",
        status="completed",
        detections=detections,
    )

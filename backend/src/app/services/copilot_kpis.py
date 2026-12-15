"""Deterministic, read-only Python KPI calculations for Feature 004 (T018, Principle IV).

Note: Performs on-demand read-only calculations only; does NOT implement the
scheduled/event-driven proactive monitoring engine (Feature 005).
"""

from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any


def _to_decimal(value: Any) -> Decimal:
    if value is None:
        return Decimal("0")
    return Decimal(str(value))


def compute_sales_kpis(
    daily_summaries: list[dict[str, Any]],
    transactions: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Compute deterministic sales vs. target and average basket value."""
    total_sales = sum((_to_decimal(d.get("total_sales")) for d in daily_summaries), Decimal("0"))
    total_target = sum((_to_decimal(d.get("target_amount")) for d in daily_summaries), Decimal("0"))
    variance = total_sales - total_target
    variance_pct = (
        ((variance / total_target) * Decimal("100")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        if total_target > 0
        else Decimal("0.00")
    )

    tx_count = len(transactions) if transactions is not None else sum(
        int(d.get("transaction_count", 0) or 0) for d in daily_summaries
    )
    avg_basket = (
        (total_sales / Decimal(tx_count)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if tx_count > 0
        else Decimal("0.00")
    )

    return {
        "days_count": len(daily_summaries),
        "total_sales": str(total_sales.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
        "total_target": str(total_target.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
        "variance": str(variance.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
        "variance_pct": str(variance_pct),
        "shortfall": variance < 0,
        "transaction_count": tx_count,
        "average_basket_value": str(avg_basket),
    }


def compute_inventory_kpis(
    balances: list[dict[str, Any]],
    reorder_threshold: int = 10,
) -> dict[str, Any]:
    """Compute deterministic inventory totals, out-of-stock, and below-reorder counts."""
    total_on_hand = sum(int(b.get("on_hand_quantity", 0) or 0) for b in balances)
    total_available = sum(int(b.get("available_quantity", 0) or 0) for b in balances)
    out_of_stock = [b for b in balances if int(b.get("available_quantity", 0) or 0) <= 0]
    below_reorder = [
        b
        for b in balances
        if 0 < int(b.get("available_quantity", 0) or 0) <= reorder_threshold
    ]
    return {
        "balance_records": len(balances),
        "total_on_hand": total_on_hand,
        "total_available": total_available,
        "out_of_stock_count": len(out_of_stock),
        "below_reorder_count": len(below_reorder),
    }


def compute_delivery_kpis(
    purchase_orders: list[dict[str, Any]],
    *,
    reference_time: datetime | None = None,
) -> dict[str, Any]:
    """Compute deterministic overdue and open purchase-order counts."""
    now = reference_time or datetime.now(UTC)
    overdue = 0
    open_orders = 0
    for po in purchase_orders:
        status = str(po.get("status", ""))
        if status in ("ordered", "in_transit", "overdue"):
            open_orders += 1
        if status == "overdue":
            overdue += 1
        elif status in ("ordered", "in_transit") and po.get("expected_delivery_at"):
            exp = po["expected_delivery_at"]
            if isinstance(exp, str):
                exp = datetime.fromisoformat(exp)
            if isinstance(exp, datetime) and exp < now:
                overdue += 1
    return {
        "total_purchase_orders": len(purchase_orders),
        "open_orders": open_orders,
        "overdue_orders": overdue,
    }


def compute_staffing_kpis(coverage_rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute deterministic shift coverage gaps."""
    gaps = [
        r
        for r in coverage_rows
        if int(r.get("scheduled_count", 0) or 0) < int(r.get("required_count", 0) or 0)
    ]
    return {
        "roles_checked": len(coverage_rows),
        "insufficient_coverage_count": len(gaps),
        "gaps": gaps,
    }


def rank_tasks_by_priority(tasks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Deterministically rank unresolved tasks by priority weight and due date."""
    weights = {"critical": 0, "high": 1, "medium": 2, "low": 3}
    unresolved = [t for t in tasks if str(t.get("status", "")) not in ("completed", "cancelled")]
    return sorted(
        unresolved,
        key=lambda t: (
            weights.get(str(t.get("priority", "medium")).lower(), 2),
            str(t.get("due_at", "")),
        ),
    )


def compute_business_margin(revenue: Any, margin_pct: Any) -> dict[str, str]:
    """Compute deterministic gross profit from revenue and gross margin percentage."""
    rev = _to_decimal(revenue)
    pct = _to_decimal(margin_pct)
    gross_profit = (rev * (pct / Decimal("100"))).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    cost = (rev - gross_profit).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return {
        "revenue": str(rev.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
        "margin_pct": str(pct),
        "gross_profit": str(gross_profit),
        "cost_of_goods": str(cost),
    }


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


def _extract_sales_amount(row: dict[str, Any]) -> Decimal:
    """Read net sales from POS daily summary rows (or legacy total_sales key)."""
    if row.get("net_sales_amount") is not None:
        return _to_decimal(row.get("net_sales_amount"))
    if row.get("total_sales") is not None:
        return _to_decimal(row.get("total_sales"))
    if row.get("gross_sales_amount") is not None:
        gross = _to_decimal(row.get("gross_sales_amount"))
        returns = _to_decimal(row.get("returns_amount"))
        return gross - returns
    return Decimal("0")


def compute_sales_kpis(
    daily_summaries: list[dict[str, Any]],
    transactions: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Compute deterministic sales vs. target and average basket value."""
    total_sales = sum((_extract_sales_amount(d) for d in daily_summaries), Decimal("0"))
    gross_sales = sum(
        (
            _to_decimal(d.get("gross_sales_amount"))
            if d.get("gross_sales_amount") is not None
            else _extract_sales_amount(d)
            for d in daily_summaries
        ),
        Decimal("0"),
    )
    returns_amount = sum(
        (_to_decimal(d.get("returns_amount")) for d in daily_summaries), Decimal("0")
    )
    target_rows = [d for d in daily_summaries if d.get("target_amount") is not None]
    has_target = len(target_rows) > 0
    total_target = sum((_to_decimal(d.get("target_amount")) for d in target_rows), Decimal("0"))

    variance: Decimal | None = None
    variance_pct: Decimal | None = None
    shortfall_pct: Decimal | None = None
    shortfall: bool | None = None
    if has_target:
        var = total_sales - total_target
        variance = var
        if total_target > 0:
            variance_pct = ((var / total_target) * Decimal("100")).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            shortfall_pct = (
                (((total_target - total_sales) / total_target) * Decimal("100")).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
                if total_sales < total_target
                else Decimal("0.00")
            )
        else:
            variance_pct = Decimal("0.00")
            shortfall_pct = Decimal("0.00")
        shortfall = var < 0

    if transactions is not None:
        tx_count = len(transactions)
        has_partial_tx_counts = False
    else:
        has_partial_tx_counts = any(
            d.get("has_transaction_counts") is False
            or (
                _extract_sales_amount(d) > Decimal("0")
                and d.get("transaction_count") is None
            )
            for d in daily_summaries
        )
        tx_count = sum(int(d.get("transaction_count", 0) or 0) for d in daily_summaries)

    if has_partial_tx_counts:
        avg_basket: str | None = None
    elif tx_count > 0:
        avg_basket = str(
            (total_sales / Decimal(tx_count)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        )
    else:
        avg_basket = "0.00"

    sale_dates = sorted(str(d["sale_date"]) for d in daily_summaries if d.get("sale_date"))

    return {
        "days_count": len(daily_summaries),
        "start_date": sale_dates[0] if sale_dates else None,
        "end_date": sale_dates[-1] if sale_dates else None,
        "total_sales": str(total_sales.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
        "net_sales_amount": str(total_sales.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
        "gross_sales_amount": str(gross_sales.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
        "returns_amount": str(returns_amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
        "has_target": has_target,
        "total_target": (
            str(total_target.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
            if has_target
            else None
        ),
        "variance": (
            str(variance.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
            if variance is not None
            else None
        ),
        "variance_pct": str(variance_pct) if variance_pct is not None else None,
        "shortfall_pct": str(shortfall_pct) if shortfall_pct is not None else None,
        "shortfall": shortfall,
        "transaction_count": tx_count,
        "has_partial_transaction_counts": has_partial_tx_counts,
        "average_basket_value": avg_basket,
    }


def detect_sales_discrepancies(
    daily_summaries: list[dict[str, Any]],
    sales_kpis: dict[str, Any],
) -> list[str]:
    """Flag inconsistencies between raw POS daily rows and aggregated sales KPIs."""
    notes: list[str] = []
    if not daily_summaries:
        return notes
    row_sum = sum((_extract_sales_amount(d) for d in daily_summaries), Decimal("0")).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    kpi_sum = _to_decimal(sales_kpis.get("total_sales")).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    if row_sum != kpi_sum:
        notes.append(
            f"Daily sales rows sum to {row_sum} but calculated total is {kpi_sum}."
        )
    if len(daily_summaries) > 1 and any(d.get("target_amount") is None for d in daily_summaries):
        notes.append(
            "Some dates in the selected period do not have a sales target configured."
        )
    return notes


def _compact_inventory_item(row: dict[str, Any], *, threshold: int) -> dict[str, Any]:
    return {
        "sku_code": row.get("sku_code"),
        "product_name": row.get("product_name"),
        "warehouse_code": row.get("warehouse_code"),
        "warehouse_name": row.get("warehouse_name"),
        "available_quantity": int(row.get("available_quantity", 0) or 0),
        "on_hand_quantity": int(row.get("on_hand_quantity", 0) or 0),
        "reorder_level": threshold,
        "stock_status": row.get("stock_status"),
        "catalog_missing": bool(row.get("catalog_missing", False)),
    }


def compute_inventory_kpis(
    balances: list[dict[str, Any]],
    reorder_threshold: int = 10,
) -> dict[str, Any]:
    """Compute deterministic inventory totals, out-of-stock, and below-reorder counts."""
    total_on_hand = sum(int(b.get("on_hand_quantity", 0) or 0) for b in balances)
    total_available = sum(int(b.get("available_quantity", 0) or 0) for b in balances)
    out_of_stock: list[dict[str, Any]] = []
    below_reorder: list[dict[str, Any]] = []
    for b in balances:
        avail = int(b.get("available_quantity", 0) or 0)
        raw_reorder = b.get("reorder_level")
        threshold = int(raw_reorder) if isinstance(raw_reorder, int) else reorder_threshold
        if avail <= 0:
            out_of_stock.append(_compact_inventory_item(b, threshold=threshold))
        elif avail <= threshold:
            below_reorder.append(_compact_inventory_item(b, threshold=threshold))
    out_of_stock_skus = {
        item.get("sku_code") or f"row-{idx}" for idx, item in enumerate(out_of_stock)
    }
    low_stock_skus = {
        item.get("sku_code") or f"row-{idx}" for idx, item in enumerate(below_reorder)
    }
    return {
        "balance_records": len(balances),
        "total_on_hand": total_on_hand,
        "total_available": total_available,
        "out_of_stock_count": len(out_of_stock),
        "out_of_stock_unique_skus": len(out_of_stock_skus),
        "below_reorder_count": len(below_reorder),
        "below_reorder_unique_skus": len(low_stock_skus),
        "out_of_stock_items": out_of_stock[:25],
        "low_stock_items": below_reorder[:25],
    }


def compute_delivery_kpis(
    purchase_orders: list[dict[str, Any]],
    *,
    reference_time: datetime | None = None,
    overdue_only: bool = False,
) -> dict[str, Any]:
    """Compute deterministic overdue and open purchase-order counts.

    When ``overdue_only`` is True, the input list is a filtered subset, so
    ``total_purchase_orders`` and ``open_orders`` cannot be established and are
    returned as ``None`` to avoid misleading "0 open orders" claims.
    """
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
        "total_purchase_orders": None if overdue_only else len(purchase_orders),
        "open_orders": None if overdue_only else open_orders,
        "overdue_orders": overdue,
        "filtered_overdue_only": overdue_only,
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


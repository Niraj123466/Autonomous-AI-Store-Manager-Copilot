"""Unit tests for deterministic copilot_kpis (T018, T022)."""

from datetime import UTC, datetime, timedelta

from app.services.copilot_kpis import (
    compute_business_margin,
    compute_delivery_kpis,
    compute_inventory_kpis,
    compute_sales_kpis,
    compute_staffing_kpis,
    rank_tasks_by_priority,
)


def test_compute_sales_kpis() -> None:
    summaries = [
        {"total_sales": "1000.00", "target_amount": "1200.00", "transaction_count": 20},
        {"total_sales": "1500.00", "target_amount": "1300.00", "transaction_count": 30},
    ]
    res = compute_sales_kpis(summaries)
    assert res["total_sales"] == "2500.00"
    assert res["total_target"] == "2500.00"
    assert res["variance"] == "0.00"
    assert res["shortfall"] is False
    assert res["transaction_count"] == 50
    assert res["average_basket_value"] == "50.00"


def test_compute_inventory_delivery_staffing_and_tasks() -> None:
    inv = compute_inventory_kpis(
        [
            {"on_hand_quantity": 0, "available_quantity": 0},
            {"on_hand_quantity": 8, "available_quantity": 8},
            {"on_hand_quantity": 50, "available_quantity": 50},
        ],
        reorder_threshold=10,
    )
    assert inv["out_of_stock_count"] == 1
    assert inv["below_reorder_count"] == 1

    now = datetime.now(UTC)
    deliv = compute_delivery_kpis(
        [
            {"status": "ordered", "expected_delivery_at": now - timedelta(days=1)},
            {"status": "received", "expected_delivery_at": now - timedelta(days=2)},
        ],
        reference_time=now,
    )
    assert deliv["overdue_orders"] == 1

    staff = compute_staffing_kpis(
        [{"role": "cashier", "required_count": 3, "scheduled_count": 2}]
    )
    assert staff["insufficient_coverage_count"] == 1

    ranked = rank_tasks_by_priority(
        [
            {"id": "1", "priority": "low", "status": "open", "due_at": "2026-12-18"},
            {"id": "2", "priority": "critical", "status": "open", "due_at": "2026-12-17"},
            {"id": "3", "priority": "high", "status": "completed", "due_at": "2026-12-16"},
        ]
    )
    assert [t["id"] for t in ranked] == ["2", "1"]

    margin = compute_business_margin("14500", "22")
    assert margin["gross_profit"] == "3190.00"


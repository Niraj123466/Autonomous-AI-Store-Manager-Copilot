"""Integration tests for Simulated POS (US1) using isolated per-test fixtures."""

from datetime import UTC, datetime

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from .helpers_sim import (
    create_isolated_store_context,
    login_headers,
    unique_suffix,
)


def test_pos_transactions_returns_and_target_summary(
    client: TestClient, db_session: Session
) -> None:
    ctx = create_isolated_store_context(db_session, suffix=unique_suffix())
    store = ctx["store"]
    sku1 = ctx["sku1"]
    sku2 = ctx["sku2"]
    headers = login_headers(client, ctx["manager"].email, ctx["password"])  # type: ignore[attr-defined]

    # Set daily sales target for 2026-12-16 (default simulated clock date)
    t_resp = client.put(
        f"/api/v1/sim/stores/{store.id}/pos/targets/2026-12-16",  # type: ignore[attr-defined]
        headers=headers,
        json={"target_amount": "50.00"},
    )
    assert t_resp.status_code == 200

    # Record multi-line POS sale (uses simulated clock)
    sale_resp = client.post(
        f"/api/v1/sim/stores/{store.id}/pos/transactions",  # type: ignore[attr-defined]
        headers=headers,
        json={
            "transaction_ref": "POS-001",
            "transaction_type": "sale",
            "items": [
                {"sku_id": str(sku1.id), "quantity": 4},  # type: ignore[attr-defined]
                {"sku_id": str(sku2.id), "quantity": 2},  # type: ignore[attr-defined]
            ],
        },
    )
    assert sale_resp.status_code == 201
    sale_body = sale_resp.json()
    assert sale_body["total_amount"] == "24.00"
    assert datetime.fromisoformat(sale_body["occurred_at"]) == datetime(
        2026, 12, 16, 8, 0, 0, tzinfo=UTC
    )

    # Record return of 1 unit of sku2 ($5.00)
    ret_resp = client.post(
        f"/api/v1/sim/stores/{store.id}/pos/transactions",  # type: ignore[attr-defined]
        headers=headers,
        json={
            "transaction_ref": "POS-RET-001",
            "transaction_type": "return",
            "items": [{"sku_id": str(sku2.id), "quantity": 1}],  # type: ignore[attr-defined]
        },
    )
    assert ret_resp.status_code == 201

    # Query daily summary
    sum_resp = client.get(
        f"/api/v1/sim/stores/{store.id}/pos/daily-summary?start_date=2026-12-16&end_date=2026-12-16",  # type: ignore[attr-defined]
        headers=headers,
    )
    assert sum_resp.status_code == 200
    summary = sum_resp.json()[0]
    assert summary["gross_sales_amount"] == "24.00"
    assert summary["returns_amount"] == "5.00"
    assert summary["net_sales_amount"] == "19.00"
    assert summary["variance"] == "-31.00"

    # Query SKU sales
    sku_resp = client.get(
        f"/api/v1/sim/stores/{store.id}/pos/sku-sales?start_date=2026-12-16&end_date=2026-12-16",  # type: ignore[attr-defined]
        headers=headers,
    )
    assert sku_resp.status_code == 200
    by_id = {row["sku_id"]: row for row in sku_resp.json()}
    assert by_id[str(sku1.id)]["net_quantity"] == 4  # type: ignore[attr-defined]
    assert by_id[str(sku2.id)]["net_quantity"] == 1  # type: ignore[attr-defined]

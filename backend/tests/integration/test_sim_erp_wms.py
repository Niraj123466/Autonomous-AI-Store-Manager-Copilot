"""Integration tests for Simulated ERP & WMS (US2) using isolated per-test fixtures."""

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from .helpers_sim import (
    create_isolated_store_context,
    login_headers,
    unique_suffix,
)


def test_erp_purchasing_and_wms_stock_operations(
    client: TestClient, db_session: Session
) -> None:
    ctx = create_isolated_store_context(db_session, suffix=unique_suffix())
    store = ctx["store"]
    wh1 = ctx["wh1"]
    wh2 = ctx["wh2"]
    sku1 = ctx["sku1"]
    supplier = ctx["supplier"]
    headers = login_headers(client, ctx["manager"].email, ctx["password"])  # type: ignore[attr-defined]

    # 1. Create and approve a Purchase Requisition, convert to PO, and receive into WH1
    req_resp = client.post(
        f"/api/v1/sim/stores/{store.id}/erp/requisitions",  # type: ignore[attr-defined]
        headers=headers,
        json={
            "requisition_ref": "REQ-001",
            "sku_id": str(sku1.id),  # type: ignore[attr-defined]
            "supplier_id": str(supplier.id),  # type: ignore[attr-defined]
            "requested_quantity": 25,
            "reason": "Low stock test",
        },
    )
    assert req_resp.status_code == 201
    req_id = req_resp.json()["id"]

    app_resp = client.patch(
        f"/api/v1/sim/stores/{store.id}/erp/requisitions/{req_id}/status",  # type: ignore[attr-defined]
        headers=headers,
        json={"status": "approved"},
    )
    assert app_resp.status_code == 200

    po_resp = client.post(
        f"/api/v1/sim/stores/{store.id}/erp/purchase-orders",  # type: ignore[attr-defined]
        headers=headers,
        json={
            "po_number": "PO-001",
            "supplier_id": str(supplier.id),  # type: ignore[attr-defined]
            "sku_id": str(sku1.id),  # type: ignore[attr-defined]
            "ordered_quantity": 25,
            "unit_cost": "2.00",
            "expected_delivery_at": "2026-12-17T08:00:00Z",
            "requisition_id": req_id,
        },
    )
    assert po_resp.status_code == 201
    po_id = po_resp.json()["id"]

    rec_resp = client.patch(
        f"/api/v1/sim/stores/{store.id}/erp/purchase-orders/{po_id}/status",  # type: ignore[attr-defined]
        headers=headers,
        json={"status": "received", "target_warehouse_id": str(wh1.id)},  # type: ignore[attr-defined]
    )
    assert rec_resp.status_code == 200
    assert rec_resp.json()["status"] == "received"

    # 2. Replenish 10 units from backroom to shelf in WH1
    rep_resp = client.post(
        f"/api/v1/sim/stores/{store.id}/wms/replenishments",  # type: ignore[attr-defined]
        headers=headers,
        json={
            "warehouse_id": str(wh1.id),  # type: ignore[attr-defined]
            "sku_id": str(sku1.id),  # type: ignore[attr-defined]
            "quantity": 10,
            "reason": "Shelf fill",
        },
    )
    assert rep_resp.status_code == 200
    assert rep_resp.json()["backroom_quantity"] == 15
    assert rep_resp.json()["shelf_quantity"] == 10

    # 3. Transfer 5 units from WH1 to WH2
    tr_resp = client.post(
        f"/api/v1/sim/stores/{store.id}/wms/transfers",  # type: ignore[attr-defined]
        headers=headers,
        json={
            "from_warehouse_id": str(wh1.id),  # type: ignore[attr-defined]
            "to_warehouse_id": str(wh2.id),  # type: ignore[attr-defined]
            "sku_id": str(sku1.id),  # type: ignore[attr-defined]
            "quantity": 5,
            "reason": "Rebalance",
        },
    )
    assert tr_resp.status_code == 200
    assert tr_resp.json()["from_balance"]["backroom_quantity"] == 10
    assert tr_resp.json()["to_balance"]["backroom_quantity"] == 5

    # 4. Negative stock adjustment rejected atomically
    bad_adj = client.post(
        f"/api/v1/sim/stores/{store.id}/wms/adjustments",  # type: ignore[attr-defined]
        headers=headers,
        json={
            "warehouse_id": str(wh2.id),  # type: ignore[attr-defined]
            "sku_id": str(sku1.id),  # type: ignore[attr-defined]
            "quantity_delta": -99,
            "location": "backroom",
            "reason": "Invalid write-off",
        },
    )
    assert bad_adj.status_code == 409
    assert bad_adj.json()["error"]["code"] == "NEGATIVE_STOCK_PROHIBITED"

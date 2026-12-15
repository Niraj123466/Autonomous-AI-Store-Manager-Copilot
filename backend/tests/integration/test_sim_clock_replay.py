"""Integration tests for Simulated Clock & Event Replay (US5 & US6) using isolated fixtures."""

from datetime import UTC, datetime

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from .helpers_sim import (
    create_isolated_store_context,
    login_headers,
    unique_suffix,
)


def test_simulated_clock_and_chronological_idempotent_replay(
    client: TestClient, db_session: Session
) -> None:
    ctx = create_isolated_store_context(db_session, suffix=unique_suffix())
    store = ctx["store"]
    sku1 = ctx["sku1"]
    admin_headers = login_headers(client, ctx["admin"].email, ctx["password"])  # type: ignore[attr-defined]

    # 1. Read initial simulated clock (2026-12-16T08:00:00Z)
    clk = client.get(
        f"/api/v1/sim/stores/{store.id}/simulation/clock",  # type: ignore[attr-defined]
        headers=admin_headers,
    )
    assert clk.status_code == 200
    assert datetime.fromisoformat(clk.json()["current_sim_time"]) == datetime(
        2026, 12, 16, 8, 0, 0, tzinfo=UTC
    )

    # 2. Reject backward clock advance
    bad_adv = client.post(
        f"/api/v1/sim/stores/{store.id}/simulation/clock/advance",  # type: ignore[attr-defined]
        headers=admin_headers,
        json={"target_time": "2026-12-16T07:00:00Z"},
    )
    assert bad_adv.status_code == 422

    # 3. Register events (out of submission order + 1 invalid event to test SAVEPOINT isolation)
    reg_resp = client.post(
        f"/api/v1/sim/stores/{store.id}/simulation/events",  # type: ignore[attr-defined]
        headers=admin_headers,
        json={
            "events": [
                {
                    "event_key": "EVT-2",
                    "event_type": "desk.customer_complaint",
                    "scheduled_at": "2026-12-16T10:00:00Z",
                    "payload": {
                        "category": "service",
                        "description": "Wait time",
                        "severity": "medium",
                    },
                },
                {
                    "event_key": "EVT-1",
                    "event_type": "pos.sale",
                    "scheduled_at": "2026-12-16T09:00:00Z",
                    "payload": {"items": [{"sku_id": str(sku1.id), "quantity": 3}]},  # type: ignore[attr-defined]
                },
                {
                    "event_key": "EVT-BAD",
                    "event_type": "unknown.type",
                    "scheduled_at": "2026-12-16T09:30:00Z",
                    "payload": {},
                },
            ]
        },
    )
    assert reg_resp.status_code == 201

    # 4. Replay up to 10:00:00Z
    rep = client.post(
        f"/api/v1/sim/stores/{store.id}/simulation/events/replay",  # type: ignore[attr-defined]
        headers=admin_headers,
        json={"target_time": "2026-12-16T10:00:00Z"},
    )
    assert rep.status_code == 200
    body = rep.json()
    assert body["processed_count"] == 2
    assert body["failed_count"] == 1
    assert datetime.fromisoformat(body["final_sim_time"]) == datetime(
        2026, 12, 16, 10, 0, 0, tzinfo=UTC
    )
    # Executed chronologically: EVT-1 (09:00), EVT-BAD (09:30), EVT-2 (10:00)
    assert [e["event_key"] for e in body["events"]] == ["EVT-1", "EVT-BAD", "EVT-2"]

    # 5. Re-registering EVT-1 + replaying produces 0 duplicate side effects
    client.post(
        f"/api/v1/sim/stores/{store.id}/simulation/events",  # type: ignore[attr-defined]
        headers=admin_headers,
        json={
            "events": [
                {
                    "event_key": "EVT-1",
                    "event_type": "pos.sale",
                    "scheduled_at": "2026-12-16T09:00:00Z",
                    "payload": {"items": [{"sku_id": str(sku1.id), "quantity": 3}]},  # type: ignore[attr-defined]
                }
            ]
        },
    )
    rep2 = client.post(
        f"/api/v1/sim/stores/{store.id}/simulation/events/replay",  # type: ignore[attr-defined]
        headers=admin_headers,
        json={},
    )
    assert rep2.status_code == 200
    assert rep2.json()["processed_count"] == 0

    # 6. Out-of-order late event (08:30Z < current 10:00Z) processes without moving clock backward
    client.post(
        f"/api/v1/sim/stores/{store.id}/simulation/events",  # type: ignore[attr-defined]
        headers=admin_headers,
        json={
            "events": [
                {
                    "event_key": "EVT-LATE",
                    "event_type": "pos.sale",
                    "scheduled_at": "2026-12-16T08:30:00Z",
                    "payload": {"items": [{"sku_id": str(sku1.id), "quantity": 1}]},  # type: ignore[attr-defined]
                }
            ]
        },
    )
    rep3 = client.post(
        f"/api/v1/sim/stores/{store.id}/simulation/events/replay",  # type: ignore[attr-defined]
        headers=admin_headers,
        json={},
    )
    assert rep3.status_code == 200
    assert rep3.json()["processed_count"] == 1
    assert rep3.json()["out_of_order_count"] == 1
    assert datetime.fromisoformat(rep3.json()["final_sim_time"]) == datetime(
        2026, 12, 16, 10, 0, 0, tzinfo=UTC
    )

    txs = client.get(
        f"/api/v1/sim/stores/{store.id}/pos/transactions",  # type: ignore[attr-defined]
        headers=admin_headers,
    ).json()
    assert len(txs) == 2  # EVT-1 + EVT-LATE only

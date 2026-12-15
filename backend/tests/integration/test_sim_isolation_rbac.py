"""Integration tests for Store Isolation & Admin-vs-Manager RBAC (US7)."""

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from .helpers_sim import (
    create_isolated_store_context,
    login_headers,
    unique_suffix,
)


def test_cross_store_isolation_and_manager_simulation_rbac(
    client: TestClient, db_session: Session
) -> None:
    ctx_a = create_isolated_store_context(db_session, suffix=f"a-{unique_suffix()}")
    ctx_b = create_isolated_store_context(db_session, suffix=f"b-{unique_suffix()}")
    store_a = ctx_a["store"]
    store_b = ctx_b["store"]

    mgr_a_headers = login_headers(client, ctx_a["manager"].email, ctx_a["password"])  # type: ignore[attr-defined]

    # 1. Manager A cannot read or mutate Store B across simulated endpoints
    for method, path in [
        ("GET", f"/api/v1/sim/stores/{store_b.id}/pos/transactions"),  # type: ignore[attr-defined]
        ("GET", f"/api/v1/sim/stores/{store_b.id}/erp/suppliers"),  # type: ignore[attr-defined]
        ("GET", f"/api/v1/sim/stores/{store_b.id}/wms/inventory"),  # type: ignore[attr-defined]
        ("GET", f"/api/v1/sim/stores/{store_b.id}/hr/shifts"),  # type: ignore[attr-defined]
        ("GET", f"/api/v1/sim/stores/{store_b.id}/desk/tasks"),  # type: ignore[attr-defined]
        ("GET", f"/api/v1/sim/stores/{store_b.id}/simulation/clock"),  # type: ignore[attr-defined]
    ]:
        resp = client.request(method, path, headers=mgr_a_headers)
        assert resp.status_code == 403

    # 2. Manager A can read own store clock/events, but gets 403 on clock/replay mutations
    assert (
        client.get(
            f"/api/v1/sim/stores/{store_a.id}/simulation/clock",  # type: ignore[attr-defined]
            headers=mgr_a_headers,
        ).status_code
        == 200
    )
    assert (
        client.get(
            f"/api/v1/sim/stores/{store_a.id}/simulation/events",  # type: ignore[attr-defined]
            headers=mgr_a_headers,
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/sim/stores/{store_a.id}/simulation/clock/advance",  # type: ignore[attr-defined]
            headers=mgr_a_headers,
            json={"seconds": 60},
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/sim/stores/{store_a.id}/simulation/events/replay",  # type: ignore[attr-defined]
            headers=mgr_a_headers,
            json={},
        ).status_code
        == 403
    )

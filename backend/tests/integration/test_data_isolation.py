"""Integration tests for cross-store, cross-manager, spoofed-scope, and DB FK isolation."""

from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.models.organization import Organization
from app.models.sales_record import SalesRecord
from app.models.sku import SKU
from app.models.store import Store
from app.models.user import User


def test_cross_store_and_cross_manager_isolation(
    client: TestClient, db_session: Session
) -> None:
    org = Organization(code="iso-org", name="Isolation Org")
    db_session.add(org)
    db_session.flush()

    store_a = Store(organization_id=org.id, code="STORE-A", name="Store A")
    store_b = Store(organization_id=org.id, code="STORE-B", name="Store B")
    db_session.add_all([store_a, store_b])
    db_session.flush()

    pwd = "ManagerPassword!123"
    mgr_a = User(
        organization_id=org.id,
        store_id=store_a.id,
        email="mgr.a@iso.example.com",
        full_name="Manager A",
        password_hash=hash_password(pwd),
        role="Manager",
        is_active=True,
        preferences_json={"theme": "light"},
    )
    mgr_a2 = User(
        organization_id=org.id,
        store_id=store_a.id,
        email="mgr.a2@iso.example.com",
        full_name="Manager A2",
        password_hash=hash_password(pwd),
        role="Manager",
        is_active=True,
        preferences_json={"theme": "dark"},
    )
    mgr_b = User(
        organization_id=org.id,
        store_id=store_b.id,
        email="mgr.b@iso.example.com",
        full_name="Manager B",
        password_hash=hash_password(pwd),
        role="Manager",
        is_active=True,
    )
    db_session.add_all([mgr_a, mgr_a2, mgr_b])
    db_session.commit()

    tok_a = client.post(
        "/api/v1/auth/login", json={"email": mgr_a.email, "password": pwd}
    ).json()["access_token"]
    headers_a = {"Authorization": f"Bearer {tok_a}"}

    # 1. Manager A can read Store A, but receives 403 for Store B
    assert client.get(f"/api/v1/stores/{store_a.id}/skus", headers=headers_a).status_code == 200
    assert client.get(f"/api/v1/stores/{store_b.id}/skus", headers=headers_a).status_code == 403
    assert client.get(f"/api/v1/stores/{store_b.id}/sales", headers=headers_a).status_code == 403

    # 2. Manager A can read/update own preferences, but receives 403 for Manager A2 (same store)
    assert client.get("/api/v1/users/me/preferences", headers=headers_a).status_code == 200
    assert (
        client.get(f"/api/v1/users/{mgr_a2.id}/preferences", headers=headers_a).status_code == 403
    )

    # 3. Spoofed role/store_id in preferences PATCH is rejected (422)
    spoof_resp = client.patch(
        "/api/v1/users/me/preferences",
        headers=headers_a,
        json={
            "preferences": {"theme": "dark"},
            "role": "Administrator",
            "store_id": str(store_b.id),
        },
    )
    assert spoof_resp.status_code == 422


def test_database_composite_fk_rejects_cross_store_sales_sku(db_session: Session) -> None:
    org = Organization(code="fk-org", name="FK Org")
    db_session.add(org)
    db_session.flush()

    store_a = Store(organization_id=org.id, code="FK-A", name="FK A")
    store_b = Store(organization_id=org.id, code="FK-B", name="FK B")
    db_session.add_all([store_a, store_b])
    db_session.flush()

    sku_a = SKU(
        store_id=store_a.id,
        sku_code="SKU-FK-1",
        name="Store A Item",
        category="Pantry",
        unit_price=Decimal("4.99"),
        reorder_level=5,
    )
    db_session.add(sku_a)
    db_session.flush()

    # SalesRecord in Store B referencing SKU in Store A MUST fail at PostgreSQL level
    cross_sale = SalesRecord(
        store_id=store_b.id,
        sku_id=sku_a.id,
        sale_date=date(2026, 12, 15),
        external_ref="CROSS-STORE-BAD",
        quantity=1,
        total_amount=Decimal("4.99"),
    )
    db_session.add(cross_sale)
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()

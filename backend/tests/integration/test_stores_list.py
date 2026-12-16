"""Integration tests for GET /api/v1/stores organization and Manager store isolation."""

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.models.organization import Organization
from app.models.store import Store
from app.models.user import User


def _login(client: TestClient, email: str, password: str) -> str:
    resp = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return str(resp.json()["access_token"])


def test_list_stores_organization_and_manager_isolation(
    client: TestClient, db_session: Session
) -> None:
    org_1 = Organization(code="org-list-1", name="Org One")
    org_2 = Organization(code="org-list-2", name="Org Two")
    db_session.add_all([org_1, org_2])
    db_session.flush()

    store_1a = Store(organization_id=org_1.id, code="S1A", name="Org1 Store A")
    store_1b = Store(organization_id=org_1.id, code="S1B", name="Org1 Store B")
    store_2a = Store(organization_id=org_2.id, code="S2A", name="Org2 Store A")
    db_session.add_all([store_1a, store_1b, store_2a])
    db_session.flush()

    pwd = "TestPassword!123"
    admin_1 = User(
        organization_id=org_1.id,
        store_id=None,
        email="admin.org1@list.example.com",
        full_name="Admin Org 1",
        password_hash=hash_password(pwd),
        role="Administrator",
        is_active=True,
    )
    admin_2 = User(
        organization_id=org_2.id,
        store_id=None,
        email="admin.org2@list.example.com",
        full_name="Admin Org 2",
        password_hash=hash_password(pwd),
        role="Administrator",
        is_active=True,
    )
    mgr_1a = User(
        organization_id=org_1.id,
        store_id=store_1a.id,
        email="mgr.1a@list.example.com",
        full_name="Manager 1A",
        password_hash=hash_password(pwd),
        role="Manager",
        is_active=True,
    )
    db_session.add_all([admin_1, admin_2, mgr_1a])
    db_session.commit()

    # Unauthenticated request rejected
    unauth = client.get("/api/v1/stores")
    assert unauth.status_code == 401

    # Admin 1 sees only Org 1 stores (even if spoofed query params are passed)
    token_admin_1 = _login(client, admin_1.email, pwd)
    res_admin_1 = client.get(
        "/api/v1/stores",
        params={"organization_id": str(org_2.id), "store_id": str(store_2a.id)},
        headers={"Authorization": f"Bearer {token_admin_1}"},
    )
    assert res_admin_1.status_code == 200, res_admin_1.text
    ids_1 = {item["id"] for item in res_admin_1.json()["items"]}
    assert ids_1 == {str(store_1a.id), str(store_1b.id)}

    # Admin 2 sees only Org 2 stores
    token_admin_2 = _login(client, admin_2.email, pwd)
    res_admin_2 = client.get(
        "/api/v1/stores",
        headers={"Authorization": f"Bearer {token_admin_2}"},
    )
    assert res_admin_2.status_code == 200, res_admin_2.text
    ids_2 = {item["id"] for item in res_admin_2.json()["items"]}
    assert ids_2 == {str(store_2a.id)}

    # Manager 1A sees ONLY their assigned store_1a (not store_1b or store_2a)
    token_mgr_1a = _login(client, mgr_1a.email, pwd)
    res_mgr_1a = client.get(
        "/api/v1/stores",
        params={"store_id": str(store_1b.id), "organization_id": str(org_2.id)},
        headers={"Authorization": f"Bearer {token_mgr_1a}"},
    )
    assert res_mgr_1a.status_code == 200, res_mgr_1a.text
    mgr_ids = [item["id"] for item in res_mgr_1a.json()["items"]]
    assert mgr_ids == [str(store_1a.id)]

    # Existing GET /api/v1/stores/{store_id} behavior preserved
    res_single = client.get(
        f"/api/v1/stores/{store_1a.id}",
        headers={"Authorization": f"Bearer {token_mgr_1a}"},
    )
    assert res_single.status_code == 200
    assert res_single.json()["id"] == str(store_1a.id)

    res_forbidden = client.get(
        f"/api/v1/stores/{store_1b.id}",
        headers={"Authorization": f"Bearer {token_mgr_1a}"},
    )
    assert res_forbidden.status_code == 403


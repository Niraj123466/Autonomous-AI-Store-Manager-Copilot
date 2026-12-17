"""Integration tests for immediate global session/JWT/refresh revocation on deactivation."""

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.store import Store
from app.services.user_service import bootstrap_initial_admin
from conftest import _truncate_test_database


def test_account_deactivation_revokes_all_sessions_immediately(
    client: TestClient, db_session: Session, test_database_url: str | None
) -> None:
    if test_database_url:
        _truncate_test_database(test_database_url)
    admin = bootstrap_initial_admin(
        db_session,
        settings=Settings(
            bootstrap_org_code="deact-org",
            bootstrap_org_name="Deact Org",
            bootstrap_admin_email="admin@deact.example.com",
            bootstrap_admin_password="AdminStrongPassword!123",
        ),
    )
    assert admin is not None
    store = Store(organization_id=admin.organization_id, code="STORE-D", name="Store D")
    db_session.add(store)
    db_session.commit()

    admin_tokens = client.post(
        "/api/v1/auth/login",
        json={"email": "admin@deact.example.com", "password": "AdminStrongPassword!123"},
    ).json()
    admin_headers = {"Authorization": f"Bearer {admin_tokens['access_token']}"}

    mgr = client.post(
        "/api/v1/admin/users",
        headers=admin_headers,
        json={
            "email": "mgr.deact@example.com",
            "full_name": "Target Manager",
            "password": "ManagerPassword!123",
            "store_id": str(store.id),
        },
    ).json()

    mgr_tokens = client.post(
        "/api/v1/auth/login",
        json={"email": "mgr.deact@example.com", "password": "ManagerPassword!123"},
    ).json()
    mgr_headers = {"Authorization": f"Bearer {mgr_tokens['access_token']}"}

    # Active before deactivation
    assert client.get("/api/v1/auth/me", headers=mgr_headers).status_code == 200

    # Deactivate Manager
    deact_resp = client.post(
        f"/api/v1/admin/users/{mgr['id']}/deactivate", headers=admin_headers
    )
    assert deact_resp.status_code == 200
    assert deact_resp.json()["is_active"] is False

    # Existing JWT access token is rejected immediately
    assert client.get("/api/v1/auth/me", headers=mgr_headers).status_code == 401
    # Existing refresh token is rejected immediately
    assert (
        client.post(
            "/api/v1/auth/refresh", json={"refresh_token": mgr_tokens["refresh_token"]}
        ).status_code
        == 401
    )
    # Future login is rejected
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"email": "mgr.deact@example.com", "password": "ManagerPassword!123"},
        ).status_code
        == 403
    )


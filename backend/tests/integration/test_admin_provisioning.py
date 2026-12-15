"""Integration tests for bootstrap-admin, Manager-only provisioning, 409 conflict, and RBAC."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.organization import Organization
from app.models.store import Store
from app.models.user import User
from app.services.user_service import BootstrapConfigError, bootstrap_initial_admin


def test_bootstrap_admin_idempotency_and_rollback(db_session: Session) -> None:
    # Missing credentials must fail cleanly and roll back org creation
    bad_settings = Settings(
        bootstrap_org_code="prod-org",
        bootstrap_org_name="Prod Org",
        bootstrap_admin_email=None,
        bootstrap_admin_password=None,
    )
    with pytest.raises(BootstrapConfigError):
        bootstrap_initial_admin(db_session, settings=bad_settings)
    assert db_session.scalar(select(func.count(Organization.id))) == 0

    # Valid bootstrap creates configured org + initial Administrator independently of seed-demo
    good_settings = Settings(
        bootstrap_org_code="prod-org",
        bootstrap_org_name="Prod Org",
        bootstrap_admin_email="admin@prod.example.com",
        bootstrap_admin_password="AdminStrongPassword!123",
    )
    admin = bootstrap_initial_admin(db_session, settings=good_settings)
    assert admin is not None
    assert admin.role == "Administrator"
    assert db_session.scalar(select(func.count(Organization.id))) == 1
    assert db_session.scalar(select(func.count(User.id))) == 1

    # Repeated bootstrap is idempotent
    second_run = bootstrap_initial_admin(db_session, settings=good_settings)
    assert second_run is None
    assert db_session.scalar(select(func.count(Organization.id))) == 1
    assert db_session.scalar(select(func.count(User.id))) == 1


def test_admin_manager_provisioning_duplicate_409_and_rbac(
    client: TestClient, db_session: Session
) -> None:
    settings = Settings(
        bootstrap_org_code="mvp-org",
        bootstrap_org_name="MVP Org",
        bootstrap_admin_email="admin@mvp.example.com",
        bootstrap_admin_password="AdminStrongPassword!123",
    )
    admin = bootstrap_initial_admin(db_session, settings=settings)
    assert admin is not None

    store = Store(organization_id=admin.organization_id, code="STORE-001", name="Demo Store")
    db_session.add(store)
    db_session.commit()

    admin_login = client.post(
        "/api/v1/auth/login",
        json={"email": "admin@mvp.example.com", "password": "AdminStrongPassword!123"},
    ).json()
    admin_headers = {"Authorization": f"Bearer {admin_login['access_token']}"}

    # Provision Manager (role is fixed to Manager server-side; extra role field rejected)
    bad_role_resp = client.post(
        "/api/v1/admin/users",
        headers=admin_headers,
        json={
            "email": "escalate@mvp.example.com",
            "full_name": "Bad",
            "password": "ManagerPassword!123",
            "store_id": str(store.id),
            "role": "Administrator",
        },
    )
    assert bad_role_resp.status_code == 422

    create_resp = client.post(
        "/api/v1/admin/users",
        headers=admin_headers,
        json={
            "email": "manager1@mvp.example.com",
            "full_name": "Manager One",
            "password": "ManagerPassword!123",
            "store_id": str(store.id),
        },
    )
    assert create_resp.status_code == 201
    created = create_resp.json()
    assert created["role"] == "Manager"
    assert created["store_id"] == str(store.id)

    # Duplicate email returns 409 USER_ALREADY_EXISTS without DB exception leakage
    dup_resp = client.post(
        "/api/v1/admin/users",
        headers=admin_headers,
        json={
            "email": "manager1@mvp.example.com",
            "full_name": "Duplicate",
            "password": "ManagerPassword!123",
            "store_id": str(store.id),
        },
    )
    assert dup_resp.status_code == 409
    assert dup_resp.json()["error"]["code"] == "USER_ALREADY_EXISTS"
    assert "psycopg" not in dup_resp.text.lower()

    # Manager cannot call Admin endpoints (403)
    mgr_login = client.post(
        "/api/v1/auth/login",
        json={"email": "manager1@mvp.example.com", "password": "ManagerPassword!123"},
    ).json()
    mgr_headers = {"Authorization": f"Bearer {mgr_login['access_token']}"}
    assert client.get("/api/v1/admin/users", headers=mgr_headers).status_code == 403
    assert (
        client.post(
            "/api/v1/admin/users",
            headers=mgr_headers,
            json={
                "email": "manager2@mvp.example.com",
                "full_name": "Manager Two",
                "password": "ManagerPassword!123",
                "store_id": str(store.id),
            },
        ).status_code
        == 403
    )


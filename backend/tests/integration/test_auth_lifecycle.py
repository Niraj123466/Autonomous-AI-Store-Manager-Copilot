"""Integration tests for login, refresh rotation, replay detection, logout, and logout-all."""

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.models.audit_log import AuditLog
from app.models.organization import Organization
from app.models.store import Store
from app.models.user import User


def _seed_manager(db_session: Session) -> tuple[User, str]:
    org = Organization(code="test-org-auth", name="Test Org")
    db_session.add(org)
    db_session.flush()
    store = Store(organization_id=org.id, code="STORE-A", name="Store A")
    db_session.add(store)
    db_session.flush()
    password = "ManagerPass!123"
    user = User(
        organization_id=org.id,
        store_id=store.id,
        email="manager.auth@example.com",
        full_name="Auth Manager",
        password_hash=hash_password(password),
        role="Manager",
        is_active=True,
    )
    db_session.add(user)
    db_session.commit()
    return user, password


def test_login_refresh_rotation_and_replay_detection(
    client: TestClient, db_session: Session
) -> None:
    user, password = _seed_manager(db_session)

    # 1. Login
    login_resp = client.post(
        "/api/v1/auth/login", json={"email": user.email, "password": password}
    )
    assert login_resp.status_code == 200
    tokens_1 = login_resp.json()
    refresh_1 = tokens_1["refresh_token"]
    access_1 = tokens_1["access_token"]

    # 2. Normal refresh rotation
    refresh_resp = client.post("/api/v1/auth/refresh", json={"refresh_token": refresh_1})
    assert refresh_resp.status_code == 200
    tokens_2 = refresh_resp.json()
    refresh_2 = tokens_2["refresh_token"]
    access_2 = tokens_2["access_token"]
    assert refresh_2 != refresh_1

    # 3. Replay old refresh_1 -> must revoke entire session family & return 401
    replay_resp = client.post("/api/v1/auth/refresh", json={"refresh_token": refresh_1})
    assert replay_resp.status_code == 401
    assert replay_resp.json()["error"]["code"] == "AUTH_REFRESH_REPLAY"

    # 4. Both refresh_2 and access_2 (and access_1) must now be rejected
    assert (
        client.post("/api/v1/auth/refresh", json={"refresh_token": refresh_2}).status_code == 401
    )
    assert (
        client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {access_2}"}).status_code
        == 401
    )
    assert (
        client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {access_1}"}).status_code
        == 401
    )

    replay_audit = db_session.scalar(
        select(AuditLog).where(AuditLog.event_type == "auth.refresh_replay_detected")
    )
    assert replay_audit is not None


def test_logout_and_logout_all_revocation(client: TestClient, db_session: Session) -> None:
    user, password = _seed_manager(db_session)

    s1 = client.post("/api/v1/auth/login", json={"email": user.email, "password": password}).json()
    s2 = client.post("/api/v1/auth/login", json={"email": user.email, "password": password}).json()
    s3 = client.post("/api/v1/auth/login", json={"email": user.email, "password": password}).json()

    # Normal logout revokes only s1
    resp = client.post(
        "/api/v1/auth/logout",
        headers={"Authorization": f"Bearer {s1['access_token']}"},
        json={"all_sessions": False},
    )
    assert resp.status_code == 204
    assert (
        client.get(
            "/api/v1/auth/me", headers={"Authorization": f"Bearer {s1['access_token']}"}
        ).status_code
        == 401
    )
    assert (
        client.get(
            "/api/v1/auth/me", headers={"Authorization": f"Bearer {s2['access_token']}"}
        ).status_code
        == 200
    )

    # Logout-all revokes s2 and s3 simultaneously
    resp_all = client.post(
        "/api/v1/auth/logout",
        headers={"Authorization": f"Bearer {s2['access_token']}"},
        json={"all_sessions": True},
    )
    assert resp_all.status_code == 204
    assert (
        client.get(
            "/api/v1/auth/me", headers={"Authorization": f"Bearer {s2['access_token']}"}
        ).status_code
        == 401
    )
    assert (
        client.get(
            "/api/v1/auth/me", headers={"Authorization": f"Bearer {s3['access_token']}"}
        ).status_code
        == 401
    )


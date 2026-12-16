"""Integration tests for Feature 009 memory APIs, RBAC, tenant isolation, and audit logs."""

import uuid

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.models.audit_log import AuditLog
from app.models.organization import Organization
from app.models.store import Store
from app.models.user import User


def _login(client: TestClient, email: str, password: str) -> dict[str, str]:
    resp = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _seed_orgs_and_users(db: Session) -> dict[str, object]:
    pwd = "MemoryPassword!123"
    org1 = Organization(code=f"mem-org1-{uuid.uuid4().hex[:6]}", name="Memory Org 1")
    org2 = Organization(code=f"mem-org2-{uuid.uuid4().hex[:6]}", name="Memory Org 2")
    db.add_all([org1, org2])
    db.flush()

    store1 = Store(organization_id=org1.id, code=f"S1-{uuid.uuid4().hex[:4]}", name="Store 1")
    store2 = Store(organization_id=org1.id, code=f"S2-{uuid.uuid4().hex[:4]}", name="Store 2")
    store_org2 = Store(
        organization_id=org2.id, code=f"S3-{uuid.uuid4().hex[:4]}", name="Org2 Store"
    )
    db.add_all([store1, store2, store_org2])
    db.flush()

    admin1 = User(
        organization_id=org1.id,
        store_id=None,
        email=f"admin1-{uuid.uuid4().hex[:6]}@example.com",
        full_name="Admin 1",
        password_hash=hash_password(pwd),
        role="Administrator",
        is_active=True,
    )
    mgr1 = User(
        organization_id=org1.id,
        store_id=store1.id,
        email=f"mgr1-{uuid.uuid4().hex[:6]}@example.com",
        full_name="Manager 1",
        password_hash=hash_password(pwd),
        role="Manager",
        is_active=True,
        preferences_json={"response_style": "bullets"},
    )
    mgr2 = User(
        organization_id=org1.id,
        store_id=store2.id,
        email=f"mgr2-{uuid.uuid4().hex[:6]}@example.com",
        full_name="Manager 2",
        password_hash=hash_password(pwd),
        role="Manager",
        is_active=True,
    )
    mgr_org2 = User(
        organization_id=org2.id,
        store_id=store_org2.id,
        email=f"mgr_org2-{uuid.uuid4().hex[:6]}@example.com",
        full_name="Org2 Manager",
        password_hash=hash_password(pwd),
        role="Manager",
        is_active=True,
    )
    db.add_all([admin1, mgr1, mgr2, mgr_org2])
    db.commit()
    return {
        "pwd": pwd,
        "org1": org1,
        "org2": org2,
        "store1": store1,
        "store2": store2,
        "store_org2": store_org2,
        "admin1": admin1,
        "mgr1": mgr1,
        "mgr2": mgr2,
        "mgr_org2": mgr_org2,
    }


def test_memory_preferences_owner_only_and_feature001_preserved(
    client: TestClient, db_session: Session
) -> None:
    data = _seed_orgs_and_users(db_session)
    pwd = str(data["pwd"])
    mgr1: User = data["mgr1"]  # type: ignore[assignment]
    mgr2: User = data["mgr2"]  # type: ignore[assignment]
    admin1: User = data["admin1"]  # type: ignore[assignment]

    h_mgr1 = _login(client, mgr1.email, pwd)
    h_mgr2 = _login(client, mgr2.email, pwd)
    h_admin1 = _login(client, admin1.email, pwd)

    # Manager 1 reads and updates own preferences via Feature 009 endpoint
    r_get = client.get("/api/v1/memory/preferences", headers=h_mgr1)
    assert r_get.status_code == 200
    assert r_get.json()["preferences"] == {"response_style": "bullets"}

    r_patch = client.patch(
        "/api/v1/memory/preferences",
        headers=h_mgr1,
        json={"preferences": {"response_style": "concise", "focus": "dairy"}},
    )
    assert r_patch.status_code == 200
    assert r_patch.json()["preferences"] == {"response_style": "concise", "focus": "dairy"}

    # Manager 2 and Admin 1 only see their own preferences via /api/v1/memory/preferences
    assert client.get("/api/v1/memory/preferences", headers=h_mgr2).json()["preferences"] == {}
    assert client.get("/api/v1/memory/preferences", headers=h_admin1).json()["preferences"] == {}

    # Feature 001 endpoints remain intact
    assert (
        client.get("/api/v1/users/me/preferences", headers=h_mgr1).json()["preferences"]
        == {"response_style": "concise", "focus": "dairy"}
    )
    assert client.get(f"/api/v1/users/{mgr1.id}/preferences", headers=h_admin1).status_code == 200
    assert client.get(f"/api/v1/users/{mgr1.id}/preferences", headers=h_mgr2).status_code == 403


def test_store_memory_crud_rbac_isolation_and_audit_persistence(
    client: TestClient, db_session: Session
) -> None:
    data = _seed_orgs_and_users(db_session)
    pwd = str(data["pwd"])
    store1: Store = data["store1"]  # type: ignore[assignment]
    store2: Store = data["store2"]  # type: ignore[assignment]
    store_org2: Store = data["store_org2"]  # type: ignore[assignment]
    admin1: User = data["admin1"]  # type: ignore[assignment]
    mgr1: User = data["mgr1"]  # type: ignore[assignment]
    mgr2: User = data["mgr2"]  # type: ignore[assignment]
    mgr_org2: User = data["mgr_org2"]  # type: ignore[assignment]

    h_admin1 = _login(client, admin1.email, pwd)
    h_mgr1 = _login(client, mgr1.email, pwd)
    h_mgr2 = _login(client, mgr2.email, pwd)
    h_mgr_org2 = _login(client, mgr_org2.email, pwd)

    # Manager 1 creates store memory for Store 1
    r_create = client.post(
        "/api/v1/memory/stores",
        headers=h_mgr1,
        json={
            "category": "delivery",
            "title": "Rear dock dairy window",
            "content": "Dairy deliveries arrive at rear dock before 06:00.",
        },
    )
    assert r_create.status_code == 201
    mem_id = r_create.json()["id"]
    assert r_create.json()["store_id"] == str(store1.id)

    # Manager 1 cannot create or list for Store 2
    assert (
        client.post(
            "/api/v1/memory/stores",
            headers=h_mgr1,
            json={"store_id": str(store2.id), "title": "X", "content": "Y"},
        ).status_code
        == 403
    )
    assert (
        client.get(f"/api/v1/memory/stores?store_id={store2.id}", headers=h_mgr1).status_code == 403
    )

    # Manager 2 (same org, Store 2) and Org2 Manager cannot get/update/delete Store 1 memory
    assert client.get(f"/api/v1/memory/stores/{mem_id}", headers=h_mgr2).status_code == 403
    assert (
        client.patch(
            f"/api/v1/memory/stores/{mem_id}", headers=h_mgr2, json={"title": "Hijack"}
        ).status_code
        == 403
    )
    assert client.delete(f"/api/v1/memory/stores/{mem_id}", headers=h_mgr2).status_code == 403
    assert client.get(f"/api/v1/memory/stores/{mem_id}", headers=h_mgr_org2).status_code == 404

    # Admin 1 can list, create, and update across org1 stores, but not org2 stores
    assert len(client.get("/api/v1/memory/stores", headers=h_admin1).json()["items"]) == 1
    r_admin_s2 = client.post(
        "/api/v1/memory/stores",
        headers=h_admin1,
        json={"store_id": str(store2.id), "title": "Store 2 note", "content": "Open at 07:00."},
    )
    assert r_admin_s2.status_code == 201
    assert (
        client.post(
            "/api/v1/memory/stores",
            headers=h_admin1,
            json={"store_id": str(store_org2.id), "title": "Cross org", "content": "Blocked"},
        ).status_code
        == 404
    )

    # Validation rejects blank title/content or extra fields
    assert (
        client.post(
            "/api/v1/memory/stores",
            headers=h_mgr1,
            json={"title": "   ", "content": "Valid"},
        ).status_code
        == 422
    )
    assert (
        client.patch(
            f"/api/v1/memory/stores/{mem_id}",
            headers=h_mgr1,
            json={"organization_id": str(store_org2.organization_id)},
        ).status_code
        == 422
    )

    # Manager 1 updates and deletes Store 1 memory; audit logs persist after delete
    r_upd = client.patch(
        f"/api/v1/memory/stores/{mem_id}",
        headers=h_mgr1,
        json={"content": "Dairy deliveries arrive before 06:30."},
    )
    assert r_upd.status_code == 200
    assert "06:30" in r_upd.json()["content"]

    r_del = client.delete(f"/api/v1/memory/stores/{mem_id}", headers=h_mgr1)
    assert r_del.status_code == 204
    assert client.get(f"/api/v1/memory/stores/{mem_id}", headers=h_mgr1).status_code == 404

    audit_events = list(
        db_session.scalars(
            select(AuditLog.event_type).where(AuditLog.target_id == mem_id)
        ).all()
    )
    assert "store_memory.created" in audit_events
    assert "store_memory.updated" in audit_events
    assert "store_memory.deleted" in audit_events
    assert "authz.denied" in audit_events


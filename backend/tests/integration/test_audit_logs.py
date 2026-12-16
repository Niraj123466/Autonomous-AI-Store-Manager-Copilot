"""Integration tests for append-only audit enforcement, visibility, and secret hygiene."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.security import hash_password
from app.models.audit_log import AuditLog
from app.models.store import Store
from app.models.user import User
from app.services import audit_service
from app.services.user_service import bootstrap_initial_admin


def test_audit_log_append_only_trigger_blocks_update_and_delete(db_session: Session) -> None:
    entry = audit_service.record_event(
        db_session,
        event_type="system.test",
        outcome="success",
        visibility_scope="admin_only",
        details={"password": "must-be-redacted", "note": "safe"},
    )
    db_session.commit()
    assert entry.details_json["password"] == "[REDACTED]"

    with pytest.raises(DBAPIError):
        db_session.execute(
            text("UPDATE audit_logs SET outcome = 'tampered' WHERE id = :id"),
            {"id": entry.id},
        )
    db_session.rollback()

    with pytest.raises(DBAPIError):
        db_session.execute(text("DELETE FROM audit_logs WHERE id = :id"), {"id": entry.id})
    db_session.rollback()

    persisted = db_session.get(AuditLog, entry.id)
    assert persisted is not None
    assert persisted.outcome == "success"


def test_audit_log_role_visibility_and_cross_store_denial(
    client: TestClient, db_session: Session
) -> None:
    admin = bootstrap_initial_admin(
        db_session,
        settings=Settings(
            bootstrap_org_code="audit-org",
            bootstrap_org_name="Audit Org",
            bootstrap_admin_email="admin@audit.example.com",
            bootstrap_admin_password="AdminStrongPassword!123",
        ),
    )
    assert admin is not None
    store_a = Store(organization_id=admin.organization_id, code="AUD-A", name="Audit A")
    store_b = Store(organization_id=admin.organization_id, code="AUD-B", name="Audit B")
    db_session.add_all([store_a, store_b])
    db_session.flush()

    mgr_pwd = "ManagerPassword!123"
    mgr_a = User(
        organization_id=admin.organization_id,
        store_id=store_a.id,
        email="mgr.a@audit.example.com",
        full_name="Manager A",
        password_hash=hash_password(mgr_pwd),
        role="Manager",
        is_active=True,
    )
    db_session.add(mgr_a)
    db_session.flush()

    # Seed one admin_only event and one store_policy_permitted event for Store A
    audit_service.record_event(
        db_session,
        event_type="auth.login_failed",
        outcome="failure",
        visibility_scope="admin_only",
        organization_id=admin.organization_id,
        store_id=store_a.id,
    )
    audit_service.record_event(
        db_session,
        event_type="admin.user_created",
        outcome="success",
        visibility_scope="store_policy_permitted",
        organization_id=admin.organization_id,
        store_id=store_a.id,
    )
    db_session.commit()

    admin_tok = client.post(
        "/api/v1/auth/login",
        json={"email": "admin@audit.example.com", "password": "AdminStrongPassword!123"},
    ).json()["access_token"]
    mgr_tok = client.post(
        "/api/v1/auth/login",
        json={"email": mgr_a.email, "password": mgr_pwd},
    ).json()["access_token"]

    # Admin sees admin_only + store_policy_permitted events
    admin_logs = client.get(
        "/api/v1/audit-logs", headers={"Authorization": f"Bearer {admin_tok}"}
    ).json()["items"]
    assert any(item["visibility_scope"] == "admin_only" for item in admin_logs)

    # Manager sees ONLY store_policy_permitted events for Store A
    mgr_logs = client.get(
        "/api/v1/audit-logs", headers={"Authorization": f"Bearer {mgr_tok}"}
    ).json()["items"]
    assert all(item["visibility_scope"] == "store_policy_permitted" for item in mgr_logs)
    assert all(item["store_id"] == str(store_a.id) for item in mgr_logs)

    # Manager querying Store B audit logs receives 403
    assert (
        client.get(
            f"/api/v1/audit-logs?store_id={store_b.id}",
            headers={"Authorization": f"Bearer {mgr_tok}"},
        ).status_code
        == 403
    )

    # BUG-008: partial & case-insensitive event_type filtering works alongside exact match
    partial_prefix = client.get(
        "/api/v1/audit-logs?event_type=admin.",
        headers={"Authorization": f"Bearer {admin_tok}"},
    ).json()["items"]
    assert any(item["event_type"] == "admin.user_created" for item in partial_prefix)
    assert all("admin." in item["event_type"].lower() for item in partial_prefix)
    assert "occurred_at" in partial_prefix[0]

    partial_case = client.get(
        "/api/v1/audit-logs?event_type=USER_CREATED",
        headers={"Authorization": f"Bearer {mgr_tok}"},
    ).json()["items"]
    assert any(item["event_type"] == "admin.user_created" for item in partial_case)


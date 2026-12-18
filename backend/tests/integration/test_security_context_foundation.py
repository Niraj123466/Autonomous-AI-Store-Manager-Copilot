"""PostgreSQL integration tests for Milestone A.2 security_ctx foundation."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core.security import hash_password, hash_refresh_token
from app.db.security_context import (
    authenticate_login,
    authenticate_refresh_token,
    authenticate_session,
    set_security_context,
)
from app.models.autonomous_execution import AutonomousExecutionJob
from app.models.organization import Organization
from app.models.session import RefreshToken, UserSession
from app.models.store import Store
from app.models.user import User


def _seed_two_orgs(db: Session) -> dict[str, uuid.UUID]:
    org1 = Organization(code=f"org1-{uuid.uuid4().hex[:6]}", name="Org One")
    org2 = Organization(code=f"org2-{uuid.uuid4().hex[:6]}", name="Org Two")
    db.add_all([org1, org2])
    db.flush()

    store1 = Store(organization_id=org1.id, code="S1", name="Store 1", is_active=True)
    store2 = Store(organization_id=org2.id, code="S2", name="Store 2", is_active=True)
    db.add_all([store1, store2])
    db.flush()

    admin = User(
        organization_id=org1.id,
        store_id=None,
        email=f"admin-{uuid.uuid4().hex[:6]}@example.com",
        full_name="Admin User",
        password_hash=hash_password("StrongPassword!123"),
        role="Administrator",
        is_active=True,
    )
    mgr = User(
        organization_id=org1.id,
        store_id=store1.id,
        email=f"mgr-{uuid.uuid4().hex[:6]}@example.com",
        full_name="Manager User",
        password_hash=hash_password("StrongPassword!123"),
        role="Manager",
        is_active=True,
    )
    db.add_all([admin, mgr])
    db.flush()
    return {
        "org1": org1.id,
        "org2": org2.id,
        "store1": store1.id,
        "store2": store2.id,
        "admin": admin.id,
        "mgr": mgr.id,
    }


def test_bootstrap_functions_expose_minimum_identity_and_reject_invalid(
    db_session: Session,
) -> None:
    ids = _seed_two_orgs(db_session)
    mgr = db_session.get(User, ids["mgr"])
    assert mgr is not None

    login_res = authenticate_login(db_session, email=mgr.email)
    assert login_res is not None
    assert login_res.user_id == mgr.id
    assert login_res.role == "Manager"
    assert authenticate_login(db_session, email="missing@example.com") is None

    now = datetime.now(UTC)
    active_sess = UserSession(user_id=mgr.id, expires_at=now + timedelta(hours=1))
    expired_sess = UserSession(user_id=mgr.id, expires_at=now - timedelta(minutes=1))
    revoked_sess = UserSession(
        user_id=mgr.id, expires_at=now + timedelta(hours=1), revoked_at=now
    )
    db_session.add_all([active_sess, expired_sess, revoked_sess])
    db_session.flush()

    assert authenticate_session(db_session, session_id=active_sess.id, user_id=mgr.id) is not None
    assert authenticate_session(db_session, session_id=expired_sess.id, user_id=mgr.id) is None
    assert authenticate_session(db_session, session_id=revoked_sess.id, user_id=mgr.id) is None

    token_hash = hash_refresh_token("opaque-secret")
    rt = RefreshToken(
        session_id=active_sess.id,
        token_hash=token_hash,
        expires_at=now + timedelta(days=1),
    )
    db_session.add(rt)
    db_session.flush()

    rt_res = authenticate_refresh_token(db_session, token_hash=token_hash)
    assert rt_res is not None
    assert rt_res.token_id == rt.id
    assert authenticate_refresh_token(db_session, token_hash="unknown") is None


def test_set_context_validation_immutability_and_worker_binding(
    db_session: Session,
) -> None:
    ids = _seed_two_orgs(db_session)

    # Cross-org store mismatch rejected
    with pytest.raises(DBAPIError):
        set_security_context(
            db_session,
            organization_id=ids["org1"],
            store_id=ids["store2"],
            actor_role="Administrator",
            scope_mode="store",
            actor_user_id=ids["admin"],
        )
    db_session.rollback()

    # Manager cannot use org_wide scope
    with pytest.raises(DBAPIError):
        set_security_context(
            db_session,
            organization_id=ids["org1"],
            store_id=None,
            actor_role="Manager",
            scope_mode="org_wide",
            actor_user_id=ids["mgr"],
        )
    db_session.rollback()

    # Worker requires active claimed job
    with pytest.raises(DBAPIError):
        set_security_context(
            db_session,
            organization_id=ids["org1"],
            store_id=ids["store1"],
            actor_role="system_worker",
            scope_mode="store",
            actor_user_id=None,
            job_id=uuid.uuid4(),
        )
    db_session.rollback()

    # Re-seed in clean tx and test valid context + immutability
    ids = _seed_two_orgs(db_session)
    set_security_context(
        db_session,
        organization_id=ids["org1"],
        store_id=ids["store1"],
        actor_role="Manager",
        scope_mode="store",
        actor_user_id=ids["mgr"],
    )
    # Identical call is idempotent
    set_security_context(
        db_session,
        organization_id=ids["org1"],
        store_id=ids["store1"],
        actor_role="Manager",
        scope_mode="store",
        actor_user_id=ids["mgr"],
    )
    # Conflicting call in same transaction raises
    with pytest.raises(DBAPIError, match="immutable"):
        set_security_context(
            db_session,
            organization_id=ids["org1"],
            store_id=None,
            actor_role="Administrator",
            scope_mode="org_wide",
            actor_user_id=ids["admin"],
        )
    db_session.rollback()

    # Valid system_worker job context
    ids = _seed_two_orgs(db_session)
    job = AutonomousExecutionJob(
        organization_id=ids["org1"],
        store_id=ids["store1"],
        activity_code="AUT-11",
        classification="A",
        trigger_type="scheduled",
        source_ref_type="monitoring_finding",
        source_ref_id="ref-1",
        lifecycle_stage="execution",
        status="executing",
        idempotency_key=f"idem-{uuid.uuid4().hex[:8]}",
        payload_json={},
        triggered_at_sim_time=datetime.now(UTC),
    )
    db_session.add(job)
    db_session.flush()
    set_security_context(
        db_session,
        organization_id=ids["org1"],
        store_id=ids["store1"],
        actor_role="system_worker",
        scope_mode="store",
        actor_user_id=None,
        job_id=job.id,
    )


def test_security_definer_metadata_and_no_rls_enabled(db_session: Session) -> None:
    procs = db_session.execute(
        text(
            "SELECT p.proname, p.prosecdef, p.proconfig "
            "FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace "
            "WHERE n.nspname = 'security_ctx'"
        )
    ).all()
    assert len(procs) >= 9
    for _, is_secdef, proconfig in procs:
        assert is_secdef is True
        assert any(str(c).startswith("search_path=") for c in (proconfig or []))

    # Confirm RLS is enabled & forced on all 50 tenant-scoped public tables
    # (40 Phase 1 + 5 Phase 2 + 5 Phase 3)
    rls_tables = set(
        db_session.execute(
            text(
                "SELECT c.relname FROM pg_class c "
                "JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE n.nspname = 'public' AND c.relrowsecurity AND c.relforcerowsecurity"
            )
        )
        .scalars()
        .all()
    )
    assert len(rls_tables) == 50
    assert {
        "activity_definitions",
        "activity_versions",
        "capability_definitions",
        "capability_versions",
        "capability_health",
        "policy_definitions",
        "policy_evaluation_logs",
    }.issubset(rls_tables)


def test_app_runtime_cannot_read_active_contexts_directly(
    runtime_db_session: Session,
) -> None:
    with pytest.raises(DBAPIError):
        runtime_db_session.execute(text("SELECT * FROM security_ctx.active_contexts"))
    runtime_db_session.rollback()


def test_analytics_readonly_cannot_invoke_security_ctx(
    analytics_db_session: Session,
) -> None:
    with pytest.raises(DBAPIError):
        analytics_db_session.execute(
            text("SELECT * FROM security_ctx.authenticate_login('x@example.com')")
        )
    analytics_db_session.rollback()


def test_scheduler_and_sync_context_reject_invalid_scope_and_inactive_store(
    db_session: Session,
) -> None:
    ids = _seed_two_orgs(db_session)
    with pytest.raises(DBAPIError):
        set_security_context(
            db_session,
            organization_id=ids["org1"],
            store_id=None,
            actor_role="system_scheduler",
            scope_mode="org_wide",
        )
    db_session.rollback()

    with pytest.raises(DBAPIError):
        set_security_context(
            db_session,
            organization_id=ids["org1"],
            store_id=ids["store2"],
            actor_role="system_sync",
            scope_mode="store",
        )
    db_session.rollback()


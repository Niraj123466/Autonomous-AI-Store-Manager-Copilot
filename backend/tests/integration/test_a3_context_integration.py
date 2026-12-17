"""PostgreSQL integration tests for Milestone A.3 pool isolation, refresh, and worker context."""

import concurrent.futures
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.core.security import hash_password, hash_refresh_token
from app.db.security_context import set_security_context
from app.models.autonomous_execution import AutonomousExecutionJob
from app.models.organization import Organization
from app.models.session import RefreshToken, UserSession
from app.models.store import Store
from app.models.user import User
from app.services import auth_service


def test_connection_pool_reuse_does_not_leak_security_context(
    test_database_url: str | None,
) -> None:
    if not test_database_url:
        import pytest

        pytest.skip("TEST_DATABASE_URL not set; skipping pool reuse test.")

    engine = create_engine(
        test_database_url, pool_size=1, max_overflow=0, pool_reset_on_return="rollback"
    )
    SessionFactory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    try:
        with SessionFactory() as s1:
            org = Organization(code=f"pool-org-{uuid.uuid4().hex[:6]}", name="Pool Org")
            s1.add(org)
            s1.flush()
            store = Store(organization_id=org.id, code="PS1", name="Pool Store", is_active=True)
            s1.add(store)
            s1.flush()
            mgr = User(
                organization_id=org.id,
                store_id=store.id,
                email=f"pool-mgr-{uuid.uuid4().hex[:6]}@example.com",
                full_name="Pool Mgr",
                password_hash=hash_password("StrongPassword!123"),
                role="Manager",
                is_active=True,
            )
            s1.add(mgr)
            s1.flush()
            set_security_context(
                s1,
                organization_id=org.id,
                store_id=store.id,
                actor_role="Manager",
                scope_mode="store",
                actor_user_id=mgr.id,
            )
            assert s1.execute(text("SELECT security_ctx.current_store_id()")).scalar() == store.id
            s1.rollback()

        # Reusing the exact same pooled connection in a new transaction must see NULL context
        with SessionFactory() as s2:
            assert s2.execute(text("SELECT security_ctx.current_org_id()")).scalar() is None
            assert s2.execute(text("SELECT security_ctx.current_store_id()")).scalar() is None
            s2.rollback()
    finally:
        engine.dispose()


def test_worker_job_context_rejects_cross_store_job_mismatch(db_session) -> None:  # type: ignore[no-untyped-def]
    org = Organization(code=f"wrk-org-{uuid.uuid4().hex[:6]}", name="Worker Org")
    db_session.add(org)
    db_session.flush()
    s1 = Store(organization_id=org.id, code="WS1", name="W Store 1", is_active=True)
    s2 = Store(organization_id=org.id, code="WS2", name="W Store 2", is_active=True)
    db_session.add_all([s1, s2])
    db_session.flush()

    job = AutonomousExecutionJob(
        organization_id=org.id,
        store_id=s1.id,
        activity_code="AUT-11",
        classification="A",
        trigger_type="scheduled",
        source_ref_type="monitoring_finding",
        source_ref_id="ref-1",
        lifecycle_stage="execution",
        status="executing",
        idempotency_key=f"wrk-{uuid.uuid4().hex[:8]}",
        payload_json={},
        triggered_at_sim_time=datetime.now(UTC),
    )
    db_session.add(job)
    db_session.flush()

    with pytest.raises(DBAPIError):
        set_security_context(
            db_session,
            organization_id=org.id,
            store_id=s2.id,
            actor_role="system_worker",
            scope_mode="store",
            actor_user_id=None,
            job_id=job.id,
        )
    db_session.rollback()


def test_concurrent_refresh_token_rotation_allows_only_one_winner(
    test_database_url: str | None,
) -> None:
    if not test_database_url:
        pytest.skip("TEST_DATABASE_URL not set; skipping concurrent refresh test.")

    engine = create_engine(test_database_url, pool_size=4, pool_reset_on_return="rollback")
    SessionFactory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    cfg = Settings(app_env="test", jwt_secret_key="test-secret-key-at-least-32-bytes-long")
    raw_refresh = f"concurrent-refresh-{uuid.uuid4().hex}"
    token_hash = hash_refresh_token(raw_refresh)
    now = datetime.now(UTC)

    try:
        with SessionFactory() as setup_db:
            org = Organization(code=f"ref-org-{uuid.uuid4().hex[:6]}", name="Refresh Org")
            setup_db.add(org)
            setup_db.flush()
            user = User(
                organization_id=org.id,
                store_id=None,
                email=f"ref-admin-{uuid.uuid4().hex[:6]}@example.com",
                full_name="Refresh Admin",
                password_hash=hash_password("StrongPassword!123"),
                role="Administrator",
                is_active=True,
            )
            setup_db.add(user)
            setup_db.flush()
            sess = UserSession(user_id=user.id, expires_at=now + timedelta(days=1))
            setup_db.add(sess)
            setup_db.flush()
            rt = RefreshToken(
                session_id=sess.id,
                token_hash=token_hash,
                expires_at=now + timedelta(days=1),
            )
            setup_db.add(rt)
            setup_db.commit()

        def _attempt_refresh() -> str:
            with SessionFactory() as db:
                try:
                    auth_service.refresh(db, refresh_token=raw_refresh, settings=cfg)
                    return "success"
                except HTTPException as exc:
                    return str(exc.detail)

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(_attempt_refresh)
            f2 = pool.submit(_attempt_refresh)
            results = [f1.result(), f2.result()]

        assert results.count("success") == 1
        assert any("AUTH_REFRESH_REPLAY" in r for r in results if r != "success")
    finally:
        engine.dispose()


def test_worker_claim_preserves_lifecycle_stage_and_security_definer_grants(
    test_database_url: str | None,
    test_runtime_database_url: str | None,
) -> None:
    """Verify 0014 worker_claim_next_job preserves lifecycle_stage and SECURITY DEFINER grants."""
    if not (test_database_url and test_runtime_database_url):
        pytest.skip("TEST_DATABASE_URL and TEST_RUNTIME_DATABASE_URL required")

    from app.db.security_context import worker_claim_next_job

    engine = create_engine(test_database_url, pool_pre_ping=True)
    rt_engine = create_engine(test_runtime_database_url, pool_pre_ping=True)
    created_org_id: uuid.UUID | None = None
    try:
        with Session(engine) as db:
            # 1. Verify SECURITY DEFINER, fixed search_path, and grants
            proc = db.execute(
                text(
                    "SELECT p.prosecdef, p.proconfig, pg_get_userbyid(p.proowner) AS owner "
                    "FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace "
                    "WHERE n.nspname = 'security_ctx' AND p.proname = 'worker_claim_next_job'"
                )
            ).first()
            assert proc is not None
            assert proc[0] is True
            assert any("search_path=pg_catalog, security_ctx" in str(c) for c in (proc[1] or []))
            assert proc[2] == "postgres"
            assert (
                db.execute(
                    text(
                        "SELECT has_function_privilege("
                        "'app_runtime', "
                        "'security_ctx.worker_claim_next_job(text, integer, timestamptz)', "
                        "'EXECUTE')"
                    )
                ).scalar()
                is True
            )
            assert (
                db.execute(
                    text(
                        "SELECT has_function_privilege("
                        "'analytics_readonly', "
                        "'security_ctx.worker_claim_next_job(text, integer, timestamptz)', "
                        "'EXECUTE')"
                    )
                ).scalar()
                is False
            )

            # 2. Seed three queued jobs at eligibility, execution, and verification stages
            org = Organization(code=f"w14-{uuid.uuid4().hex[:6]}", name="W14 Org")
            db.add(org)
            db.flush()
            created_org_id = org.id
            store = Store(organization_id=org.id, code="W14", name="W14 Store", is_active=True)
            db.add(store)
            db.flush()

            now = datetime.now(UTC)
            jobs = []
            for idx, stage in enumerate(("eligibility", "execution", "verification")):
                j = AutonomousExecutionJob(
                    organization_id=org.id,
                    store_id=store.id,
                    activity_code="AUT-11",
                    classification="A",
                    trigger_type="manual",
                    source_ref_type="sku",
                    source_ref_id=f"sku-{idx}",
                    idempotency_key=f"w14-{stage}-{uuid.uuid4().hex[:6]}",
                    status="queued",
                    lifecycle_stage=stage,
                    triggered_at_sim_time=now + timedelta(seconds=idx),
                    created_at=now + timedelta(seconds=idx),
                )
                db.add(j)
                jobs.append((j, stage))
            db.commit()
            stage_map = {
                "eligibility": "evaluating",
                "execution": "executing",
                "verification": "verifying",
            }
            expected_by_id = {j.id: (stage, stage_map[stage]) for j, stage in jobs}

        # 3. Claim each job as app_runtime and confirm lifecycle_stage & status mapping
        for _ in range(3):
            with Session(rt_engine) as rt_db:
                claimed = worker_claim_next_job(
                    rt_db, worker_id="w14-test", lease_seconds=60, now=now
                )
                assert claimed is not None
                job_id, _, _ = claimed
                rt_db.commit()

            with Session(engine) as check_db:
                row = check_db.get(AutonomousExecutionJob, job_id)
                assert row is not None
                exp_stage, exp_status = expected_by_id[job_id]
                assert row.lifecycle_stage == exp_stage
                assert row.status == exp_status
    finally:
        if created_org_id is not None:
            with Session(engine) as cleanup_db:
                cleanup_db.execute(
                    text("DELETE FROM public.autonomous_execution_jobs WHERE organization_id = :o"),
                    {"o": created_org_id},
                )
                cleanup_db.execute(
                    text(
                        "DELETE FROM public.autonomous_execution_states WHERE organization_id = :o"
                    ),
                    {"o": created_org_id},
                )
                cleanup_db.execute(
                    text("DELETE FROM public.stores WHERE organization_id = :o"),
                    {"o": created_org_id},
                )
                cleanup_db.execute(
                    text("DELETE FROM public.organizations WHERE id = :o"),
                    {"o": created_org_id},
                )
                cleanup_db.commit()
        rt_engine.dispose()
        engine.dispose()

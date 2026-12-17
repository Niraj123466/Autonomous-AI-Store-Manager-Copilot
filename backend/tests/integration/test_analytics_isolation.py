"""Real PostgreSQL security & isolation tests for Milestone A.5."""

import concurrent.futures
import uuid
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.core.security import hash_password
from app.db.security_context import (
    claim_analytics_ticket,
    hash_analytics_ticket,
    issue_analytics_ticket,
)
from app.db.session import create_analytics_engine
from app.models.organization import Organization
from app.models.sku import SKU
from app.models.store import Store
from app.models.user import User
from app.services.analytics_service import AnalyticsService


def _seed_analytics_tenants(test_database_url: str) -> dict[str, Any]:
    engine = create_engine(test_database_url, pool_pre_ping=True)
    SessionFactory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with SessionFactory() as db:
        org1 = Organization(code=f"ana-o1-{uuid.uuid4().hex[:6]}", name="Analytics Org 1")
        org2 = Organization(code=f"ana-o2-{uuid.uuid4().hex[:6]}", name="Analytics Org 2")
        db.add_all([org1, org2])
        db.flush()

        s1a = Store(organization_id=org1.id, code="A1A", name="Ana Store 1A", is_active=True)
        s1b = Store(organization_id=org1.id, code="A1B", name="Ana Store 1B", is_active=True)
        s2a = Store(organization_id=org2.id, code="A2A", name="Ana Store 2A", is_active=True)
        db.add_all([s1a, s1b, s2a])
        db.flush()

        admin1 = User(
            organization_id=org1.id,
            store_id=None,
            email=f"ana-adm1-{uuid.uuid4().hex[:6]}@example.com",
            full_name="Ana Admin 1",
            password_hash=hash_password("StrongPassword!123"),
            role="Administrator",
            is_active=True,
        )
        mgr1a = User(
            organization_id=org1.id,
            store_id=s1a.id,
            email=f"ana-mgr1a-{uuid.uuid4().hex[:6]}@example.com",
            full_name="Ana Mgr 1A",
            password_hash=hash_password("StrongPassword!123"),
            role="Manager",
            is_active=True,
        )
        db.add_all([admin1, mgr1a])
        db.flush()

        sku1a = SKU(
            store_id=s1a.id,
            sku_code="ANA-1A",
            name="Ana Milk 1A",
            category="dairy",
            unit_price=3.50,
            reorder_level=10,
        )
        sku1b = SKU(
            store_id=s1b.id,
            sku_code="ANA-1B",
            name="Ana Milk 1B",
            category="dairy",
            unit_price=4.00,
            reorder_level=10,
        )
        sku2a = SKU(
            store_id=s2a.id,
            sku_code="ANA-2A",
            name="Ana Milk 2A",
            category="dairy",
            unit_price=5.00,
            reorder_level=10,
        )
        db.add_all([sku1a, sku1b, sku2a])
        db.commit()
        ids: dict[str, Any] = {
            "org1": org1.id,
            "org2": org2.id,
            "s1a": s1a.id,
            "s1b": s1b.id,
            "s2a": s2a.id,
            "admin1": admin1.id,
            "mgr1a": mgr1a.id,
            "sku1a": sku1a.id,
            "sku1b": sku1b.id,
            "sku2a": sku2a.id,
        }
    engine.dispose()
    return ids


def _cleanup_analytics_tenants(test_database_url: str, ids: dict[str, Any]) -> None:
    engine = create_engine(test_database_url, pool_pre_ping=True)
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM security_ctx.analytics_tickets"))
        conn.execute(
            text("DELETE FROM public.skus WHERE id IN (:a, :b, :c)"),
            {"a": ids["sku1a"], "b": ids["sku1b"], "c": ids["sku2a"]},
        )
        conn.execute(
            text("DELETE FROM public.users WHERE id IN (:a, :b)"),
            {"a": ids["admin1"], "b": ids["mgr1a"]},
        )
        conn.execute(
            text("DELETE FROM public.stores WHERE id IN (:a, :b, :c)"),
            {"a": ids["s1a"], "b": ids["s1b"], "c": ids["s2a"]},
        )
        conn.execute(
            text("DELETE FROM public.organizations WHERE id IN (:a, :b)"),
            {"a": ids["org1"], "b": ids["org2"]},
        )
    engine.dispose()


def test_missing_analytics_config_fails_closed() -> None:
    settings = Settings(app_env="test", analytics_database_url=None)
    with pytest.raises(ValueError, match="ANALYTICS_DATABASE_URL is required"):
        create_analytics_engine(settings=settings)


def test_analytics_ticket_hash_only_single_use_and_expiry(
    test_database_url: str | None,
    test_runtime_database_url: str | None,
    test_analytics_database_url: str | None,
) -> None:
    if not (test_database_url and test_runtime_database_url and test_analytics_database_url):
        pytest.skip("TEST_*_DATABASE_URL required")
    ids = _seed_analytics_tenants(test_database_url)
    admin_engine = create_engine(test_database_url, pool_pre_ping=True)
    rt_engine = create_engine(test_runtime_database_url, pool_pre_ping=True)
    ana_engine = create_engine(test_analytics_database_url, pool_pre_ping=True)
    try:
        # 1. Issue ticket as app_runtime and verify hash-only at rest
        with Session(rt_engine) as rt_db:
            raw_ticket = issue_analytics_ticket(
                rt_db,
                organization_id=ids["org1"],
                store_id=ids["s1a"],
                actor_role="Manager",
                scope_mode="store",
                actor_user_id=ids["mgr1a"],
            )
            rt_db.commit()

        with admin_engine.connect() as conn:
            stored_hashes = conn.execute(
                text("SELECT ticket_hash FROM security_ctx.analytics_tickets")
            ).scalars().all()
            assert raw_ticket not in stored_hashes
            assert hash_analytics_ticket(raw_ticket) in stored_hashes

        # 2. Claim once succeeds; second claim fails (single-use)
        with Session(ana_engine) as ana_db:
            claim_analytics_ticket(ana_db, raw_ticket=raw_ticket)
            ana_db.commit()
            with pytest.raises(DBAPIError):
                claim_analytics_ticket(ana_db, raw_ticket=raw_ticket)
            ana_db.rollback()

        # 3. Expired ticket (> 30s) is rejected
        with Session(rt_engine) as rt_db:
            expired_ticket = issue_analytics_ticket(
                rt_db,
                organization_id=ids["org1"],
                store_id=ids["s1a"],
                actor_role="Manager",
                scope_mode="store",
                actor_user_id=ids["mgr1a"],
            )
            rt_db.commit()
        with admin_engine.begin() as conn:
            conn.execute(
                text(
                    "UPDATE security_ctx.analytics_tickets "
                    "SET expires_at = now() - interval '1 second' "
                    "WHERE ticket_hash = :h"
                ),
                {"h": hash_analytics_ticket(expired_ticket)},
            )
        with Session(ana_engine) as ana_db:
            with pytest.raises(DBAPIError):
                claim_analytics_ticket(ana_db, raw_ticket=expired_ticket)
            ana_db.rollback()
    finally:
        admin_engine.dispose()
        rt_engine.dispose()
        ana_engine.dispose()
        _cleanup_analytics_tenants(test_database_url, ids)


def test_concurrent_analytics_ticket_claims_allow_only_one_winner(
    test_database_url: str | None,
    test_runtime_database_url: str | None,
    test_analytics_database_url: str | None,
) -> None:
    if not (test_database_url and test_runtime_database_url and test_analytics_database_url):
        pytest.skip("TEST_*_DATABASE_URL required")
    ids = _seed_analytics_tenants(test_database_url)
    rt_engine = create_engine(test_runtime_database_url, pool_pre_ping=True)
    ana_engine = create_engine(test_analytics_database_url, pool_size=4, pool_pre_ping=True)
    try:
        with Session(rt_engine) as rt_db:
            raw_ticket = issue_analytics_ticket(
                rt_db,
                organization_id=ids["org1"],
                store_id=ids["s1a"],
                actor_role="Manager",
                scope_mode="store",
                actor_user_id=ids["mgr1a"],
            )
            rt_db.commit()

        def _claim() -> str:
            with Session(ana_engine) as db:
                try:
                    claim_analytics_ticket(db, raw_ticket=raw_ticket)
                    db.commit()
                    return "claimed"
                except DBAPIError:
                    db.rollback()
                    return "rejected"

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(_claim)
            f2 = pool.submit(_claim)
            results = [f1.result(), f2.result()]
        assert results.count("claimed") == 1
        assert results.count("rejected") == 1
    finally:
        rt_engine.dispose()
        ana_engine.dispose()
        _cleanup_analytics_tenants(test_database_url, ids)


def test_analytics_readonly_role_privileges_and_rls_views(
    test_database_url: str | None,
    test_runtime_database_url: str | None,
    test_analytics_database_url: str | None,
) -> None:
    if not (test_database_url and test_runtime_database_url and test_analytics_database_url):
        pytest.skip("TEST_*_DATABASE_URL required")
    ids = _seed_analytics_tenants(test_database_url)
    rt_engine = create_engine(test_runtime_database_url, pool_pre_ping=True)
    ana_engine = create_engine(
        test_analytics_database_url, pool_size=1, max_overflow=0, pool_reset_on_return="rollback"
    )
    ana_factory = sessionmaker(bind=ana_engine, autoflush=False, autocommit=False)
    try:
        # 1. Cannot SET ROLE app_runtime, call set_context, or read sensitive tables
        with Session(ana_engine) as ana_db:
            with pytest.raises(DBAPIError):
                ana_db.execute(text("SET ROLE app_runtime"))
            ana_db.rollback()
            with pytest.raises(DBAPIError):
                ana_db.execute(
                    text(
                        "SELECT security_ctx.set_context("
                        ":o, :s, 'Administrator', 'org_wide', :u, NULL)"
                    ),
                    {"o": ids["org1"], "s": None, "u": ids["admin1"]},
                )
            ana_db.rollback()
            for forbidden_tbl in ("public.users", "public.mcp_servers", "public.audit_logs"):
                with pytest.raises(DBAPIError):
                    ana_db.execute(text(f"SELECT * FROM {forbidden_tbl}"))
                ana_db.rollback()
            # Unset context returns 0 rows on curated views
            assert (
                ana_db.execute(text("SELECT count(*) FROM analytics.v_sku_catalog")).scalar() == 0
            )
            ana_db.rollback()

        # 2. AnalyticsService enforces scope and queries curated views under FORCE RLS
        svc = AnalyticsService(
            settings=Settings(
                app_env="test",
                database_url=test_runtime_database_url,
                analytics_database_url=test_analytics_database_url,
            )
        )
        mgr_ctx: Any = SimpleNamespace(
            user_id=ids["mgr1a"],
            role="Manager",
            organization_id=ids["org1"],
            store_id=ids["s1a"],
        )
        adm_ctx: Any = SimpleNamespace(
            user_id=ids["admin1"],
            role="Administrator",
            organization_id=ids["org1"],
            store_id=None,
        )

        with Session(rt_engine) as rt_db:
            # Manager sees only Store 1A
            mgr_rows = svc.query_curated_view(
                rt_db, ctx=mgr_ctx, view_name="v_sku_catalog", analytics_session_factory=ana_factory
            )
            assert {r["id"] for r in mgr_rows} == {ids["sku1a"]}

            # Manager requesting Store 1B or org_wide is rejected
            with pytest.raises(HTTPException) as exc_store:
                svc.query_curated_view(
                    rt_db,
                    ctx=mgr_ctx,
                    view_name="v_sku_catalog",
                    requested_store_id=ids["s1b"],
                    analytics_session_factory=ana_factory,
                )
            assert exc_store.value.status_code == 403

            # Admin org_wide sees Org 1 (Store 1A + 1B), never Org 2
            adm_rows = svc.query_curated_view(
                rt_db,
                ctx=adm_ctx,
                view_name="v_sku_catalog",
                org_wide=True,
                analytics_session_factory=ana_factory,
            )
            assert {r["id"] for r in adm_rows} == {ids["sku1a"], ids["sku1b"]}

        # 3. Pool reuse (pool_size=1) does not leak context to next transaction
        with Session(ana_engine) as next_db:
            assert next_db.execute(text("SELECT security_ctx.current_org_id()")).scalar() is None
            assert (
                next_db.execute(text("SELECT count(*) FROM analytics.v_sku_catalog")).scalar() == 0
            )
    finally:
        rt_engine.dispose()
        ana_engine.dispose()
        _cleanup_analytics_tenants(test_database_url, ids)


def test_failed_analytics_query_does_not_allow_ticket_replay(
    test_database_url: str | None,
    test_runtime_database_url: str | None,
    test_analytics_database_url: str | None,
) -> None:
    if not (test_database_url and test_runtime_database_url and test_analytics_database_url):
        pytest.skip("TEST_*_DATABASE_URL required")
    ids = _seed_analytics_tenants(test_database_url)
    rt_engine = create_engine(test_runtime_database_url, pool_pre_ping=True)
    ana_engine = create_engine(
        test_analytics_database_url, pool_size=1, max_overflow=0, pool_reset_on_return="rollback"
    )
    ana_factory = sessionmaker(bind=ana_engine, autoflush=False, autocommit=False)
    try:
        with Session(rt_engine) as rt_db:
            raw_ticket = issue_analytics_ticket(
                rt_db,
                organization_id=ids["org1"],
                store_id=ids["s1a"],
                actor_role="Manager",
                scope_mode="store",
                actor_user_id=ids["mgr1a"],
            )
            rt_db.commit()

        # Simulate a query failure after claim_analytics_ticket inside AnalyticsService's
        # savepoint pattern: ticket consumption must still commit and resist replay.
        ana_db = ana_factory()
        try:
            ana_db.execute(text("SET LOCAL statement_timeout = '5000ms'"))
            claim_analytics_ticket(ana_db, raw_ticket=raw_ticket)
            with pytest.raises(DBAPIError), ana_db.begin_nested():
                ana_db.execute(text("SELECT * FROM analytics.nonexistent_view"))
            ana_db.commit()
        finally:
            ana_db.close()

        # Replay of the same ticket must be rejected
        with Session(ana_engine) as replay_db:
            with pytest.raises(
                DBAPIError, match="invalid, expired, or already-used analytics ticket"
            ):
                claim_analytics_ticket(replay_db, raw_ticket=raw_ticket)
            replay_db.rollback()
    finally:
        rt_engine.dispose()
        ana_engine.dispose()
        _cleanup_analytics_tenants(test_database_url, ids)

"""Non-superuser PostgreSQL RLS isolation tests for Milestone A.4."""

import uuid

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from app.core.security import hash_password
from app.db.security_context import set_security_context
from app.models.organization import Organization
from app.models.sku import SKU
from app.models.store import Store
from app.models.user import User


def _seed_rls_tenants_committed(test_database_url: str) -> dict[str, uuid.UUID]:
    engine = create_engine(test_database_url, pool_pre_ping=True)
    SessionFactory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with SessionFactory() as setup_db:
        org1 = Organization(code=f"rls-o1-{uuid.uuid4().hex[:6]}", name="RLS Org 1")
        org2 = Organization(code=f"rls-o2-{uuid.uuid4().hex[:6]}", name="RLS Org 2")
        setup_db.add_all([org1, org2])
        setup_db.flush()

        s1a = Store(organization_id=org1.id, code="S1A", name="Store 1A", is_active=True)
        s1b = Store(organization_id=org1.id, code="S1B", name="Store 1B", is_active=True)
        s2a = Store(organization_id=org2.id, code="S2A", name="Store 2A", is_active=True)
        setup_db.add_all([s1a, s1b, s2a])
        setup_db.flush()

        admin1 = User(
            organization_id=org1.id,
            store_id=None,
            email=f"rls-admin1-{uuid.uuid4().hex[:6]}@example.com",
            full_name="Admin 1",
            password_hash=hash_password("StrongPassword!123"),
            role="Administrator",
            is_active=True,
        )
        mgr1a = User(
            organization_id=org1.id,
            store_id=s1a.id,
            email=f"rls-mgr1a-{uuid.uuid4().hex[:6]}@example.com",
            full_name="Mgr 1A",
            password_hash=hash_password("StrongPassword!123"),
            role="Manager",
            is_active=True,
        )
        setup_db.add_all([admin1, mgr1a])
        setup_db.flush()

        sku1a = SKU(
            store_id=s1a.id, sku_code="SKU-1A", name="Milk 1A", category="dairy",
            unit_price=3.50, reorder_level=10,
        )
        sku1b = SKU(
            store_id=s1b.id, sku_code="SKU-1B", name="Milk 1B", category="dairy",
            unit_price=4.00, reorder_level=10,
        )
        sku2a = SKU(
            store_id=s2a.id, sku_code="SKU-2A", name="Milk 2A", category="dairy",
            unit_price=5.00, reorder_level=10,
        )
        setup_db.add_all([sku1a, sku1b, sku2a])
        setup_db.commit()
        ids = {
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


def _cleanup_rls_tenants(test_database_url: str, ids: dict[str, uuid.UUID]) -> None:
    engine = create_engine(test_database_url, pool_pre_ping=True)
    with engine.begin() as conn:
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


def test_rls_no_context_fails_closed_under_app_runtime(
    test_database_url: str | None,
    runtime_db_session: Session,
) -> None:
    if not test_database_url:
        pytest.skip("TEST_DATABASE_URL required")
    ids = _seed_rls_tenants_committed(test_database_url)
    try:
        # Without security_ctx, app_runtime sees 0 rows across protected tables
        assert runtime_db_session.execute(text("SELECT count(*) FROM public.users")).scalar() == 0
        assert runtime_db_session.execute(text("SELECT count(*) FROM public.stores")).scalar() == 0
        assert runtime_db_session.execute(text("SELECT count(*) FROM public.skus")).scalar() == 0
    finally:
        _cleanup_rls_tenants(test_database_url, ids)


def test_rls_manager_store_isolation_and_write_enforcement(
    test_database_url: str | None,
    runtime_db_session: Session,
) -> None:
    if not test_database_url:
        pytest.skip("TEST_DATABASE_URL required")
    ids = _seed_rls_tenants_committed(test_database_url)
    try:
        # Manager cannot establish org_wide
        with pytest.raises(DBAPIError):
            set_security_context(
                runtime_db_session,
                organization_id=ids["org1"],
                store_id=None,
                actor_role="Manager",
                scope_mode="org_wide",
                actor_user_id=ids["mgr1a"],
            )
        runtime_db_session.rollback()

        # Valid Manager context for Store 1A
        set_security_context(
            runtime_db_session,
            organization_id=ids["org1"],
            store_id=ids["s1a"],
            actor_role="Manager",
            scope_mode="store",
            actor_user_id=ids["mgr1a"],
        )

        visible_skus = (
            runtime_db_session.execute(text("SELECT id FROM public.skus")).scalars().all()
        )
        assert ids["sku1a"] in visible_skus
        assert ids["sku1b"] not in visible_skus
        assert ids["sku2a"] not in visible_skus

        # INSERT into Store 1B rejected by RLS WITH CHECK
        with pytest.raises(DBAPIError):
            runtime_db_session.execute(
                text(
                    "INSERT INTO public.skus (id, store_id, sku_code, name, category, unit_price, "
                    "reorder_level) VALUES (:id, :sid, 'BAD', 'Bad', 'dairy', 1.0, 1)"
                ),
                {"id": uuid.uuid4(), "sid": ids["s1b"]},
            )
        runtime_db_session.rollback()

        # Re-establish Store 1A context and verify DELETE on Store 1B affects 0 rows
        set_security_context(
            runtime_db_session,
            organization_id=ids["org1"],
            store_id=ids["s1a"],
            actor_role="Manager",
            scope_mode="store",
            actor_user_id=ids["mgr1a"],
        )
        deleted = runtime_db_session.execute(
            text("DELETE FROM public.skus WHERE id = :id"), {"id": ids["sku1b"]}
        )
        assert deleted.rowcount == 0
    finally:
        runtime_db_session.rollback()
        _cleanup_rls_tenants(test_database_url, ids)


def test_rls_admin_org_wide_sees_own_org_only(
    test_database_url: str | None,
    runtime_db_session: Session,
) -> None:
    if not test_database_url:
        pytest.skip("TEST_DATABASE_URL required")
    ids = _seed_rls_tenants_committed(test_database_url)
    try:
        set_security_context(
            runtime_db_session,
            organization_id=ids["org1"],
            store_id=None,
            actor_role="Administrator",
            scope_mode="org_wide",
            actor_user_id=ids["admin1"],
        )
        visible_skus = (
            runtime_db_session.execute(text("SELECT id FROM public.skus")).scalars().all()
        )
        assert ids["sku1a"] in visible_skus
        assert ids["sku1b"] in visible_skus
        assert ids["sku2a"] not in visible_skus
    finally:
        runtime_db_session.rollback()
        _cleanup_rls_tenants(test_database_url, ids)

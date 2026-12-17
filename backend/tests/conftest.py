"""Shared pytest fixtures for unit and PostgreSQL integration tests."""

import os
from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

from app.core.deps import get_db
from app.main import create_app


def _assert_safe_test_target(url: str, *, env_var_name: str) -> None:
    """Reject production environments or non-PostgreSQL URLs without leaking secrets."""
    if os.getenv("APP_ENV", "").strip().lower() == "production":
        raise RuntimeError(f"{env_var_name} cannot be used when APP_ENV=production.")
    try:
        parsed = make_url(url)
    except Exception as exc:
        raise ValueError(f"{env_var_name} is not a valid database URL.") from exc
    if not parsed.drivername.startswith("postgresql") or not parsed.database:
        raise ValueError(f"{env_var_name} must point to a PostgreSQL test database.")
    if parsed.host not in {"localhost", "127.0.0.1", "::1"}:
        raise RuntimeError(f"{env_var_name} must target a local PostgreSQL host.")
    if "test" not in parsed.database.lower():
        raise RuntimeError(f"{env_var_name} must target a designated '*test*' database.")


def assert_non_superuser_role(
    session: Session,
    *,
    forbid_app_runtime_membership: bool = False,
) -> str:
    """Verify the connected DB role is non-superuser, NOBYPASSRLS, and optionally isolated."""
    row = session.execute(
        text(
            "SELECT current_user, rolsuper, rolbypassrls "
            "FROM pg_roles WHERE rolname = current_user"
        )
    ).first()
    if row is None:
        raise RuntimeError("Unable to inspect current_user in pg_roles.")
    role_name, is_super, is_bypassrls = str(row[0]), bool(row[1]), bool(row[2])
    if is_super:
        raise PermissionError(
            f"Test role '{role_name}' must not be a PostgreSQL superuser."
        )
    if is_bypassrls:
        raise PermissionError(
            f"Test role '{role_name}' must have NOBYPASSRLS."
        )
    if forbid_app_runtime_membership:
        if role_name == "app_runtime":
            raise PermissionError("Analytics test role must not be app_runtime.")
        has_app_runtime = session.execute(
            text(
                "SELECT CASE WHEN EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_runtime') "
                "THEN pg_has_role(current_user, 'app_runtime', 'MEMBER') ELSE false END"
            )
        ).scalar()
        if bool(has_app_runtime):
            raise PermissionError(
                f"Analytics test role '{role_name}' must not be a member of app_runtime."
            )
    return role_name


def _open_non_superuser_session(
    url: str,
    *,
    env_var_name: str,
    forbid_app_runtime_membership: bool = False,
) -> Generator[Session, None, None]:
    """Open a rollback-isolated PostgreSQL session after verifying non-superuser invariants."""
    _assert_safe_test_target(url, env_var_name=env_var_name)
    engine = create_engine(url, pool_pre_ping=True)
    connection = engine.connect()
    transaction = connection.begin()
    testing_session_local = sessionmaker(
        bind=connection,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
        join_transaction_mode="create_savepoint",
    )
    session = testing_session_local()
    try:
        assert_non_superuser_role(
            session, forbid_app_runtime_membership=forbid_app_runtime_membership
        )
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()
        engine.dispose()


@pytest.fixture(scope="session")
def test_database_url() -> str | None:
    """Return configured PostgreSQL test database URL if present."""
    return os.getenv("TEST_DATABASE_URL")


def _truncate_test_database(url: str) -> None:
    """Deterministically clean all test tables after committed TestClient integration tests."""
    _assert_safe_test_target(url, env_var_name="TEST_DATABASE_URL")
    engine = create_engine(url, pool_pre_ping=True)
    try:
        with engine.begin() as conn:
            tables = conn.execute(
                text(
                    "SELECT tablename FROM pg_tables "
                    "WHERE schemaname = 'public' "
                    "AND tablename NOT IN "
                    "('alembic_version', 'activity_definitions', 'activity_versions')"
                )
            ).scalars().all()
            if tables:
                quoted = ", ".join(f'public."{t}"' for t in tables)
                conn.execute(text(f"TRUNCATE TABLE {quoted} RESTART IDENTITY CASCADE"))
            has_act = conn.execute(
                text("SELECT to_regclass('public.activity_definitions') IS NOT NULL")
            ).scalar()
            if has_act:
                import importlib.util
                from pathlib import Path

                mig_path = (
                    Path(__file__).resolve().parents[1]
                    / "alembic"
                    / "versions"
                    / "0013_legacy_activity_definitions.py"
                )
                spec = importlib.util.spec_from_file_location("mig_0013", mig_path)
                if spec and spec.loader:
                    mod = importlib.util.module_from_spec(spec)
                    spec.loader.exec_module(mod)
                    mod.seed_legacy_activities(conn)
            has_cap = conn.execute(
                text("SELECT to_regclass('public.capability_definitions') IS NOT NULL")
            ).scalar()
            if has_cap:
                import importlib.util
                from pathlib import Path

                mig15_path = (
                    Path(__file__).resolve().parents[1]
                    / "alembic"
                    / "versions"
                    / "0015_capability_registry_schema.py"
                )
                spec15 = importlib.util.spec_from_file_location("mig_0015", mig15_path)
                if spec15 and spec15.loader:
                    mod15 = importlib.util.module_from_spec(spec15)
                    spec15.loader.exec_module(mod15)
                    mod15.seed_builtin_capabilities(conn)
            has_ctx = conn.execute(
                text("SELECT to_regclass('security_ctx.active_contexts') IS NOT NULL")
            ).scalar()
            if has_ctx:
                conn.execute(text("TRUNCATE TABLE security_ctx.active_contexts"))
    finally:
        engine.dispose()


@pytest.fixture()
def db_session(
    request: pytest.FixtureRequest, test_database_url: str | None
) -> Generator[Session, None, None]:
    """Provide an isolated transactional PostgreSQL session for integration tests."""
    if not test_database_url:
        pytest.skip("TEST_DATABASE_URL not set; skipping PostgreSQL integration test.")

    uses_client = "client" in request.fixturenames
    if uses_client:
        _assert_safe_test_target(test_database_url, env_var_name="TEST_DATABASE_URL")

    engine = create_engine(test_database_url, pool_pre_ping=True, pool_reset_on_return="rollback")
    connection = engine.connect()
    transaction = None if uses_client else connection.begin()
    testing_session_local = sessionmaker(
        bind=connection if not uses_client else engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
        **(
            {"join_transaction_mode": "create_savepoint"}
            if not uses_client
            else {}
        ),
    )
    session = testing_session_local()
    try:
        if request.node.fspath.basename.startswith("test_copilot_"):
            from sqlalchemy import func, select

            from app.core.config import Settings
            from app.models.organization import Organization
            from app.models.store import Store
            from app.services.seed_service import seed_demo_data

            if session.scalar(select(Store.id).limit(1)) is None:
                seed_demo_data(
                    session,
                    settings=Settings(
                        app_env="test", demo_manager_password="DemoPassword!123"
                    ),
                )
            if (session.scalar(select(func.count(Organization.id))) or 0) < 2:
                session.add(
                    Organization(code="org-test-secondary", name="Secondary Test Org")
                )
                session.flush()
            if uses_client:
                session.commit()
        yield session
    finally:
        session.close()
        if transaction is not None:
            transaction.rollback()
        connection.close()
        engine.dispose()
        if uses_client:
            _truncate_test_database(test_database_url)


@pytest.fixture()
def client(
    db_session: Session,
    test_database_url: str | None,
) -> Generator[TestClient, None, None]:
    """FastAPI TestClient giving each HTTP request its own independent DB session/transaction."""
    if not test_database_url:
        pytest.skip("TEST_DATABASE_URL not set; skipping PostgreSQL TestClient test.")
    app = create_app()
    req_engine = create_engine(
        test_database_url, pool_pre_ping=True, pool_reset_on_return="rollback"
    )
    req_session_factory = sessionmaker(
        bind=req_engine, autoflush=False, autocommit=False, expire_on_commit=False
    )

    def _override_get_db() -> Generator[Session, None, None]:
        # Commit any pending test-setup writes so the new request transaction sees them
        if db_session.in_transaction():
            db_session.commit()
        req_db = req_session_factory()
        try:
            yield req_db
        finally:
            req_db.close()

    app.dependency_overrides[get_db] = _override_get_db
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        req_engine.dispose()


@pytest.fixture(scope="session")
def test_runtime_database_url() -> str | None:
    """Return explicitly configured non-superuser runtime test database URL."""
    raw = os.getenv("TEST_RUNTIME_DATABASE_URL")
    return raw.strip() if raw and raw.strip() else None


@pytest.fixture(scope="session")
def test_analytics_database_url() -> str | None:
    """Return explicitly configured non-superuser analytics test database URL."""
    raw = os.getenv("TEST_ANALYTICS_DATABASE_URL")
    return raw.strip() if raw and raw.strip() else None


@pytest.fixture()
def runtime_db_session(
    test_runtime_database_url: str | None,
) -> Generator[Session, None, None]:
    """Provide a rollback-isolated session connected as non-superuser app_runtime."""
    if not test_runtime_database_url:
        pytest.skip("TEST_RUNTIME_DATABASE_URL not set; skipping non-superuser runtime test.")
    yield from _open_non_superuser_session(
        test_runtime_database_url,
        env_var_name="TEST_RUNTIME_DATABASE_URL",
        forbid_app_runtime_membership=False,
    )


@pytest.fixture()
def analytics_db_session(
    test_analytics_database_url: str | None,
) -> Generator[Session, None, None]:
    """Provide a rollback-isolated session connected as non-superuser analytics_readonly."""
    if not test_analytics_database_url:
        pytest.skip(
            "TEST_ANALYTICS_DATABASE_URL not set; skipping non-superuser analytics test."
        )
    yield from _open_non_superuser_session(
        test_analytics_database_url,
        env_var_name="TEST_ANALYTICS_DATABASE_URL",
        forbid_app_runtime_membership=True,
    )


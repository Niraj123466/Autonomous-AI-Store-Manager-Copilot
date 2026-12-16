"""Shared pytest fixtures for unit and PostgreSQL integration tests."""

import os
from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.deps import get_db
from app.main import create_app


@pytest.fixture(scope="session")
def test_database_url() -> str | None:
    """Return configured PostgreSQL test database URL if present."""
    return os.getenv("TEST_DATABASE_URL")


@pytest.fixture()
def db_session(
    request: pytest.FixtureRequest, test_database_url: str | None
) -> Generator[Session, None, None]:
    """Provide an isolated transactional PostgreSQL session for integration tests."""
    if not test_database_url:
        pytest.skip("TEST_DATABASE_URL not set; skipping PostgreSQL integration test.")
    engine = create_engine(test_database_url, pool_pre_ping=True)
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
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()
        engine.dispose()


@pytest.fixture()
def client(db_session: Session) -> Generator[TestClient, None, None]:
    """FastAPI TestClient wired to the transactional test DB session."""
    app = create_app()

    def _override_get_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as test_client:
        yield test_client


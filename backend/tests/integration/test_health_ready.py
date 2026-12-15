"""Integration tests for /health and /ready orchestration endpoints (SC-005)."""

import time
from collections.abc import Generator

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.deps import get_db
from app.main import create_app


def test_health_and_ready_within_target_latency(client: TestClient) -> None:
    start_health = time.perf_counter()
    health_resp = client.get("/health")
    health_elapsed = time.perf_counter() - start_health
    assert health_resp.status_code == 200
    assert health_resp.json() == {"status": "ok"}
    assert health_elapsed < 1.0

    start_ready = time.perf_counter()
    ready_resp = client.get("/ready")
    ready_elapsed = time.perf_counter() - start_ready
    assert ready_resp.status_code == 200
    assert ready_resp.json() == {"status": "ready", "database": "ok"}
    assert ready_elapsed < 1.0


def test_ready_returns_503_without_leaking_secrets_when_db_unavailable() -> None:
    app = create_app()

    class BrokenSession:
        def execute(self, *_args: object, **_kwargs: object) -> None:
            raise RuntimeError("postgresql://secret_user:super_secret_pw@db:5432/prod")

    def _broken_db() -> Generator[Session, None, None]:
        yield BrokenSession()  # type: ignore[misc]

    app.dependency_overrides[get_db] = _broken_db
    with TestClient(app) as test_client:
        resp = test_client.get("/ready")

    assert resp.status_code == 503
    assert resp.json() == {"status": "not_ready", "database": "unavailable"}
    assert "super_secret_pw" not in resp.text
    assert "postgresql://" not in resp.text


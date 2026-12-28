"""Unit tests for Milestone 1 pooled analytics engine, config, and simulated-clock window."""

import uuid
from datetime import UTC, date, datetime
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from fastapi import HTTPException

from app.core.config import Settings
from app.db import session as db_session_mod
from app.services.analytics_service import (
    AGGREGATION_ONLY_VIEWS,
    ALLOWED_ANALYTICS_VIEWS,
    AnalyticsService,
)


def _ana_settings(**overrides: object) -> Settings:
    base: dict[str, object] = {
        "app_env": "test",
        "database_url": "postgresql+psycopg://app_runtime:pw@localhost:5432/store_manager_test",
        "migration_database_url": "postgresql+psycopg://postgres:pw@localhost:5432/store_manager_test",
        "analytics_database_url": "postgresql+psycopg://analytics_readonly:pw@localhost:5432/store_manager_test",
    }
    base.update(overrides)
    return Settings(**base)  # type: ignore[arg-type]


def test_default_feature_flag_and_allowlists() -> None:
    s = _ana_settings()
    assert s.copilot_dynamic_analytics_enabled is False
    assert s.analytics_min_group_size == 5
    assert frozenset(
        {"v_operational_tasks", "v_customer_complaints", "v_service_tickets"}
    ) == AGGREGATION_ONLY_VIEWS
    assert AGGREGATION_ONLY_VIEWS.issubset(ALLOWED_ANALYTICS_VIEWS)
    assert len(ALLOWED_ANALYTICS_VIEWS) == 16


def test_production_rejects_min_group_size_below_five() -> None:
    with pytest.raises(ValueError, match="analytics_min_group_size"):
        _ana_settings(app_env="production", analytics_min_group_size=4)


def test_missing_analytics_url_fails_closed() -> None:
    s = _ana_settings(analytics_database_url=None)
    db_session_mod.dispose_analytics_engine()
    with pytest.raises(ValueError, match="ANALYTICS_DATABASE_URL is required"):
        db_session_mod.get_analytics_engine(settings=s)


def test_pooled_analytics_engine_reused_and_disposed() -> None:
    db_session_mod.dispose_analytics_engine()
    fake_engine = MagicMock()
    s = _ana_settings()
    try:
        with patch.object(
            db_session_mod, "create_analytics_engine", return_value=fake_engine
        ) as mk:
            e1 = db_session_mod.get_analytics_engine(settings=s)
            e2 = db_session_mod.get_analytics_engine(settings=s)
            assert e1 is e2
            mk.assert_called_once()
        db_session_mod.dispose_analytics_engine()
        fake_engine.dispose.assert_called_once()
    finally:
        db_session_mod.dispose_analytics_engine()


def test_sales_inventory_window_uses_simulated_store_clock_and_validates_dates() -> None:
    svc = AnalyticsService(settings=_ana_settings())
    store_id = uuid.uuid4()
    mgr_ctx = SimpleNamespace(
        role="Manager",
        organization_id=uuid.uuid4(),
        store_id=store_id,
        user_id=uuid.uuid4(),
    )
    adm_ctx = SimpleNamespace(
        role="Administrator",
        organization_id=uuid.uuid4(),
        store_id=None,
        user_id=uuid.uuid4(),
    )
    fake_sim_time = datetime(2025, 6, 15, 12, 0, tzinfo=UTC)

    with (
        patch(
            "app.services.analytics_service.simulated_clock_service.get_current_time",
            return_value=fake_sim_time,
        ),
        patch.object(svc, "_run_ticketed_query", return_value=[]) as run_fn,
    ):
        svc.query_sales_inventory_window(MagicMock(), ctx=mgr_ctx, days=30)  # type: ignore[arg-type]

    params = run_fn.call_args.kwargs["params"]
    assert params["end_date"] == date(2025, 6, 15)
    assert params["start_date"] == date(2025, 5, 17)

    # Org-wide admin without explicit dates -> 400
    with pytest.raises(HTTPException) as exc_info:
        svc.query_sales_inventory_window(MagicMock(), ctx=adm_ctx, org_wide=True)  # type: ignore[arg-type]
    assert exc_info.value.status_code == 400

    # Invalid inverted date range -> 400
    with pytest.raises(HTTPException) as exc_info2:
        svc.query_sales_inventory_window(
            MagicMock(),
            ctx=mgr_ctx,  # type: ignore[arg-type]
            start_date=date(2025, 6, 20),
            end_date=date(2025, 6, 10),
        )
    assert exc_info2.value.status_code == 400

    # Oversized > 366 day window -> 400
    with pytest.raises(HTTPException) as exc_info3:
        svc.query_sales_inventory_window(
            MagicMock(),
            ctx=mgr_ctx,  # type: ignore[arg-type]
            start_date=date(2024, 1, 1),
            end_date=date(2025, 6, 15),
        )
    assert exc_info3.value.status_code == 400

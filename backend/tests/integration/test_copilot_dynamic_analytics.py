"""PostgreSQL integration tests for Milestone 3 LangGraph dynamic analytics integration."""

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from unittest.mock import MagicMock

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.adapters.llm import MockLLMProvider
from app.adapters.llm.base import LLMToolResult
from app.core.config import Settings
from app.core.security import hash_password
from app.db.session import dispose_analytics_engine
from app.models.organization import Organization
from app.models.sales_record import SalesRecord
from app.models.simulation import SimulatedClock
from app.models.sku import SKU
from app.models.store import Store
from app.models.user import User
from app.schemas.analytics_plan import (
    AnalyticsDateRange,
    AnalyticsMetric,
    AnalyticsOrderBy,
    AnalyticsQueryPlan,
)
from app.services.analytics_service import AnalyticsService
from app.services.copilot_graph import CopilotGraph, IntentClassification


def test_copilot_graph_dynamic_analytics_e2e_and_safety(
    test_database_url: str | None,
    test_runtime_database_url: str | None,
    test_analytics_database_url: str | None,
) -> None:
    if not (test_database_url and test_runtime_database_url and test_analytics_database_url):
        pytest.skip("TEST_* database URLs not configured.")

    admin_eng = create_engine(test_database_url, pool_pre_ping=True)
    SessionAdmin = sessionmaker(bind=admin_eng, autoflush=False, autocommit=False)
    tag = uuid.uuid4().hex[:6]

    try:
        with SessionAdmin() as db:
            assert db.execute(text("SELECT current_database()")).scalar() == "store_manager_test"
            org = Organization(code=f"m3-{tag}", name="M3 Org")
            db.add(org)
            db.flush()
            s1 = Store(organization_id=org.id, code=f"M3A{tag[:3]}", name="M3 S1", is_active=True)
            db.add(s1)
            db.flush()
            db.add(
                SimulatedClock(
                    store_id=s1.id,
                    timezone="UTC",
                    current_sim_time=datetime(2025, 6, 15, 12, 0, tzinfo=UTC),
                )
            )
            mgr = User(
                organization_id=org.id,
                store_id=s1.id,
                email=f"m3-{tag}@example.com",
                full_name="M3 Manager",
                password_hash=hash_password("StrongPassword!123"),
                role="Manager",
                is_active=True,
            )
            sku = SKU(
                store_id=s1.id,
                sku_code="M3-1",
                name="Milk",
                category="dairy",
                unit_price=Decimal("5.00"),
                reorder_level=5,
            )
            db.add_all([mgr, sku])
            db.flush()
            db.add(
                SalesRecord(
                    store_id=s1.id,
                    sku_id=sku.id,
                    sale_date=date(2025, 6, 10),
                    external_ref=f"m3-{tag}-1",
                    quantity=6,
                    total_amount=Decimal("30.00"),
                )
            )
            db.commit()
            org_id, s1_id, mgr_id = org.id, s1.id, mgr.id

        cfg = Settings(
            app_env="test",
            database_url=test_runtime_database_url,
            migration_database_url=test_database_url,
            analytics_database_url=test_analytics_database_url,
            copilot_dynamic_analytics_enabled=True,
        )
        dispose_analytics_engine()
        ana_svc = AnalyticsService(settings=cfg)

        # 1. Flag enabled + valid plan executes through AnalyticsService and synthesizes answer
        llm_ok = MockLLMProvider(
            structured_responses=[
                IntentClassification(intent="analysis", in_domain=True),
                AnalyticsQueryPlan(
                    dataset="daily_sales",
                    dimensions=["category"],
                    metrics=[AnalyticsMetric(agg="sum", field="total_amount", alias="revenue")],
                    date_range=AnalyticsDateRange(
                        date_field="sale_date", relative_period="last_30_days"
                    ),
                    order_by=[AnalyticsOrderBy(field="revenue", direction="desc")],
                    limit=10,
                ),
            ],
            tool_responses=[LLMToolResult(text="Dairy generated $30.00 in sales over the period.")],
        )
        with SessionAdmin() as db:
            g = CopilotGraph(
                db=db,
                llm_provider=llm_ok,
                settings=cfg,
                analytics_service=ana_svc,
                dynamic_analytics_enabled=True,
            )
            res = g.run_turn(
                user_message="Compare sales performance by category over the last 30 days",
                history=[],
                organization_id=org_id,
                store_id=s1_id,
                user_id=mgr_id,
                role="Manager",
            )
        assert res["assistant_response"] == "Dairy generated $30.00 in sales over the period."
        assert res["analytics_meta"] is not None
        assert res["analytics_meta"]["row_count"] == 1
        assert res["analytics_meta"]["outcome"] == "success"
        # No SQL exposed in manager-facing response or evidence
        assert "SELECT " not in res["assistant_response"]
        assert "sql_text" not in res["evidence"]

        # 2. Clarification plan does NOT hit database
        mock_ana = MagicMock()
        llm_clar = MockLLMProvider(
            structured_responses=[
                IntentClassification(intent="analysis", in_domain=True),
                AnalyticsQueryPlan(
                    needs_clarification=True,
                    clarification_question="Which date range would you like to compare?",
                ),
            ]
        )
        with SessionAdmin() as db:
            g_clar = CopilotGraph(
                db=db,
                llm_provider=llm_clar,
                settings=cfg,
                analytics_service=mock_ana,
                dynamic_analytics_enabled=True,
            )
            res_clar = g_clar.run_turn(
                user_message="Compare sales performance by category",
                history=[],
                organization_id=org_id,
                store_id=s1_id,
                user_id=mgr_id,
                role="Manager",
            )
        assert "date range" in res_clar["assistant_response"].lower()
        mock_ana.execute_compiled_query.assert_not_called()

        # 3. Missing Admin store scope asks clarification rather than widening to org-wide
        with SessionAdmin() as db:
            g_adm = CopilotGraph(
                db=db,
                llm_provider=MockLLMProvider(
                    structured_responses=[IntentClassification(intent="analysis", in_domain=True)]
                ),
                settings=cfg,
                analytics_service=mock_ana,
                dynamic_analytics_enabled=True,
                org_wide_analytics=False,
            )
            res_adm = g_adm.run_turn(
                user_message="Compare sales performance by category over the last 30 days",
                history=[],
                organization_id=org_id,
                store_id=None,
                user_id=mgr_id,
                role="Administrator",
            )
        assert "specify which store" in res_adm["assistant_response"].lower()
        mock_ana.execute_compiled_query.assert_not_called()

        # 4. DB execution failure returns safe plain-English error (no SQL/secret leak)
        failing_ana = MagicMock()
        failing_ana.execute_compiled_query.side_effect = RuntimeError("FATAL: secret pg dsn")
        llm_fail = MockLLMProvider(
            structured_responses=[
                IntentClassification(intent="analysis", in_domain=True),
                AnalyticsQueryPlan(
                    dataset="daily_sales",
                    dimensions=["category"],
                    metrics=[AnalyticsMetric(agg="sum", field="total_amount", alias="revenue")],
                ),
            ]
        )
        with SessionAdmin() as db:
            g_fail = CopilotGraph(
                db=db,
                llm_provider=llm_fail,
                settings=cfg,
                analytics_service=failing_ana,
                dynamic_analytics_enabled=True,
            )
            res_fail = g_fail.run_turn(
                user_message="Compare sales performance by category over the last 30 days",
                history=[],
                organization_id=org_id,
                store_id=s1_id,
                user_id=mgr_id,
                role="Manager",
            )
        assert "could not retrieve live analytics" in res_fail["assistant_response"].lower()
        assert "secret pg dsn" not in res_fail["assistant_response"].lower()

        # 5. Flag disabled preserves Path A behavior (never calls analytics node)
        llm_off = MockLLMProvider(
            structured_responses=[IntentClassification(intent="analysis", in_domain=True)],
            tool_responses=[LLMToolResult(text="Handled by existing Path A tool.")],
        )
        with SessionAdmin() as db:
            g_off = CopilotGraph(
                db=db,
                llm_provider=llm_off,
                settings=cfg,
                analytics_service=mock_ana,
                dynamic_analytics_enabled=False,
            )
            res_off = g_off.run_turn(
                user_message="Compare sales performance by category over the last 30 days",
                history=[],
                organization_id=org_id,
                store_id=s1_id,
                user_id=mgr_id,
                role="Manager",
            )
        assert res_off["assistant_response"] == "Handled by existing Path A tool."
        assert res_off["analytics_meta"] is None
        mock_ana.execute_compiled_query.assert_not_called()
    finally:
        dispose_analytics_engine()
        with admin_eng.begin() as conn:
            for tbl in ("sales_records", "skus", "simulated_clocks"):
                conn.execute(
                    text(
                        f"DELETE FROM public.{tbl} WHERE store_id IN "
                        "(SELECT id FROM public.stores WHERE organization_id IN "
                        "(SELECT id FROM public.organizations WHERE code = :c))"
                    ),
                    {"c": f"m3-{tag}"},
                )
        admin_eng.dispose()


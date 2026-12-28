"""Unit tests for Milestone 2 schema, catalog, validator, and parameterized SQL compiler."""

from datetime import date
from typing import Any
from unittest.mock import MagicMock

import pytest
from pydantic import ValidationError

from app.schemas.analytics_plan import (
    AnalyticsDateRange,
    AnalyticsFilter,
    AnalyticsMetric,
    AnalyticsOrderBy,
    AnalyticsQueryPlan,
)
from app.services.analytics_query_validator import (
    AnalyticsPlanValidationError,
    validate_analytics_query_plan,
)
from app.services.analytics_service import AnalyticsService
from app.services.analytics_sql_compiler import compile_analytics_query


def test_valid_plan_and_clarification_contract() -> None:
    plan = AnalyticsQueryPlan(
        dataset="daily_sales",
        dimensions=["category"],
        metrics=[AnalyticsMetric(agg="sum", field="total_amount", alias="revenue")],
        filters=[AnalyticsFilter(field="category", operator="eq", value="dairy")],
        date_range=AnalyticsDateRange(date_field="sale_date", relative_period="last_7_days"),
        order_by=[AnalyticsOrderBy(field="revenue", direction="desc")],
        limit=10,
    )
    validated = validate_analytics_query_plan(
        plan, actor_role="Manager", sim_today=date(2025, 6, 15)
    )
    assert validated is not None
    assert validated.date_range is not None
    assert validated.date_range.start_date == date(2025, 6, 9)
    assert validated.date_range.end_date == date(2025, 6, 15)

    compiled = compile_analytics_query(validated)
    assert compiled.sql_text.startswith("SELECT ")
    assert "FROM analytics.v_daily_sales" in compiled.sql_text
    assert "dairy" not in compiled.sql_text  # bound parameter only!
    assert "dairy" in compiled.params.values()
    assert compiled.params["lim"] == 11  # limit + 1 truncation probe

    # Clarification plan succeeds without dataset and produces None (zero SQL/DB)
    clar = AnalyticsQueryPlan(
        needs_clarification=True,
        clarification_question="Which store or date range would you like to analyze?",
    )
    assert validate_analytics_query_plan(clar, actor_role="Manager", sim_today=None) is None


def test_strict_schema_rejects_extra_fields_coercion_and_bad_clarification() -> None:
    # Extra unknown field forbidden
    with pytest.raises(ValidationError):
        AnalyticsQueryPlan(
            dataset="daily_sales",
            dimensions=["category"],
            sql="DROP TABLE users",
        )

    # Strict typing rejects coerced string int for limit
    with pytest.raises(ValidationError):
        AnalyticsQueryPlan(
            dataset="daily_sales",
            dimensions=["category"],
            limit="10",
        )

    # Clarification plan must not carry dataset
    with pytest.raises(ValidationError):
        AnalyticsQueryPlan(
            needs_clarification=True,
            clarification_question="Which period?",
            dataset="daily_sales",
        )

    # Clarification plan requires non-blank question
    with pytest.raises(ValidationError):
        AnalyticsQueryPlan(needs_clarification=True, clarification_question="   ")

    # Excessive limit rejected
    with pytest.raises(ValidationError):
        AnalyticsQueryPlan(dataset="daily_sales", dimensions=["category"], limit=201)


def test_validator_blocks_scope_override_unknown_fields_and_bad_types() -> None:
    # Unknown dataset
    with pytest.raises(AnalyticsPlanValidationError, match="Unknown analytics dataset"):
        validate_analytics_query_plan(
            AnalyticsQueryPlan(dataset="users", dimensions=["email"]),
            actor_role="Manager",
            sim_today=date(2025, 6, 15),
        )

    # Scope field override forbidden
    with pytest.raises(AnalyticsPlanValidationError, match="scope field 'store_id'"):
        validate_analytics_query_plan(
            AnalyticsQueryPlan(
                dataset="daily_sales",
                dimensions=["category"],
                filters=[AnalyticsFilter(field="store_id", operator="eq", value="other-store")],
            ),
            actor_role="Manager",
            sim_today=date(2025, 6, 15),
        )

    # Bool rejected for numeric filter
    with pytest.raises(AnalyticsPlanValidationError, match="requires a number"):
        validate_analytics_query_plan(
            AnalyticsQueryPlan(
                dataset="daily_sales",
                dimensions=["category"],
                filters=[AnalyticsFilter(field="quantity", operator="gt", value=True)],
            ),
            actor_role="Manager",
            sim_today=date(2025, 6, 15),
        )

    # sum on string field rejected
    with pytest.raises(AnalyticsPlanValidationError, match="requires a numeric field"):
        validate_analytics_query_plan(
            AnalyticsQueryPlan(
                dataset="daily_sales",
                dimensions=["category"],
                metrics=[AnalyticsMetric(agg="sum", field="sku_code", alias="bad_sum")],
            ),
            actor_role="Manager",
            sim_today=date(2025, 6, 15),
        )

    # Reserved SQL alias rejected
    with pytest.raises(AnalyticsPlanValidationError, match="reserved"):
        validate_analytics_query_plan(
            AnalyticsQueryPlan(
                dataset="daily_sales",
                metrics=[AnalyticsMetric(agg="sum", field="total_amount", alias="select")],
            ),
            actor_role="Manager",
            sim_today=date(2025, 6, 15),
        )

    # Inverted date range rejected
    with pytest.raises(AnalyticsPlanValidationError, match="on or after"):
        validate_analytics_query_plan(
            AnalyticsQueryPlan(
                dataset="daily_sales",
                dimensions=["category"],
                date_range=AnalyticsDateRange(
                    date_field="sale_date",
                    start_date="2025-06-20",
                    end_date="2025-06-10",
                ),
            ),
            actor_role="Manager",
            sim_today=date(2025, 6, 15),
        )


def test_confidential_aggregation_only_enforcement_and_having_clause() -> None:
    # Raw row dump rejected
    with pytest.raises(AnalyticsPlanValidationError, match="requires count aggregation"):
        validate_analytics_query_plan(
            AnalyticsQueryPlan(dataset="customer_complaints", dimensions=["category"]),
            actor_role="Manager",
            sim_today=date(2025, 6, 15),
        )

    # Non-count aggregation bypass rejected
    with pytest.raises(AnalyticsPlanValidationError, match="not permitted"):
        validate_analytics_query_plan(
            AnalyticsQueryPlan(
                dataset="service_tickets",
                dimensions=["priority"],
                metrics=[AnalyticsMetric(agg="min", field="created_date", alias="earliest")],
            ),
            actor_role="Manager",
            sim_today=date(2025, 6, 15),
        )

    # Grouping by id rejected
    with pytest.raises(AnalyticsPlanValidationError, match="not allowed"):
        validate_analytics_query_plan(
            AnalyticsQueryPlan(
                dataset="operational_tasks",
                dimensions=["id"],
                metrics=[AnalyticsMetric(agg="count", field="id", alias="cnt")],
            ),
            actor_role="Manager",
            sim_today=date(2025, 6, 15),
        )

    # More than 3 narrow filters rejected
    with pytest.raises(AnalyticsPlanValidationError, match="at most 3 filters"):
        validate_analytics_query_plan(
            AnalyticsQueryPlan(
                dataset="customer_complaints",
                dimensions=["category"],
                metrics=[AnalyticsMetric(agg="count", field="id", alias="cnt")],
                filters=[
                    AnalyticsFilter(field="category", operator="eq", value="a"),
                    AnalyticsFilter(field="severity", operator="eq", value="high"),
                    AnalyticsFilter(field="reported_date", operator="gte", value="2025-01-01"),
                    AnalyticsFilter(field="reported_date", operator="lte", value="2025-06-01"),
                ],
            ),
            actor_role="Manager",
            sim_today=date(2025, 6, 15),
        )

    # Production enforces min_group_size >= 5 even if caller passes 1
    valid = validate_analytics_query_plan(
        AnalyticsQueryPlan(
            dataset="customer_complaints",
            dimensions=["category"],
            metrics=[AnalyticsMetric(agg="count", field="id", alias="complaint_count")],
        ),
        actor_role="Manager",
        sim_today=date(2025, 6, 15),
        app_env="production",
        configured_min_group_size=1,
    )
    assert valid is not None
    assert valid.min_group_size == 5
    compiled = compile_analytics_query(valid)
    assert "HAVING COUNT(*) >= :p_0" in compiled.sql_text
    assert compiled.params["p_0"] == 5


def test_sqli_payloads_parameterized_and_raw_sql_rejected_by_service() -> None:
    payload = "dairy' OR '1'='1; DROP TABLE users;--"
    plan = AnalyticsQueryPlan(
        dataset="daily_sales",
        dimensions=["category"],
        metrics=[AnalyticsMetric(agg="sum", field="total_amount", alias="revenue")],
        filters=[AnalyticsFilter(field="sku_name", operator="ilike_prefix", value=payload)],
    )
    validated = validate_analytics_query_plan(
        plan, actor_role="Manager", sim_today=date(2025, 6, 15)
    )
    assert validated is not None
    compiled = compile_analytics_query(validated)
    assert "DROP TABLE" not in compiled.sql_text
    assert "ILIKE :p_0 ESCAPE '\\'" in compiled.sql_text
    assert compiled.params["p_0"] == f"{payload}%"

    # AnalyticsService rejects raw SQL string outright
    svc = AnalyticsService()
    raw_sql: Any = "SELECT * FROM public.users"
    with pytest.raises(TypeError, match="CompiledAnalyticsQuery"):
        svc.execute_compiled_query(MagicMock(), ctx=MagicMock(), compiled=raw_sql)


def test_sales_inventory_compiles_to_simulated_clock_function() -> None:
    plan = AnalyticsQueryPlan(
        dataset="sales_inventory",
        dimensions=["category"],
        metrics=[
            AnalyticsMetric(agg="sum", field="available_quantity", alias="avail_units"),
            AnalyticsMetric(agg="sum", field="total_revenue", alias="rev"),
        ],
        date_range=AnalyticsDateRange(date_field="last_sale_date", relative_period="last_30_days"),
    )
    validated = validate_analytics_query_plan(
        plan, actor_role="Manager", sim_today=date(2025, 6, 15)
    )
    assert validated is not None
    compiled = compile_analytics_query(validated)
    assert "FROM analytics.fn_sales_inventory_window(:p_0, :p_1)" in compiled.sql_text
    assert compiled.params["p_0"] == date(2025, 5, 17)
    assert compiled.params["p_1"] == date(2025, 6, 15)

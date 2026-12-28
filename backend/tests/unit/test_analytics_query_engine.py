"""Unit tests for Milestone 2 schema, catalog, validator, and parameterized SQL compiler."""

from datetime import date
from typing import Any
from unittest.mock import MagicMock

import pytest
from pydantic import ValidationError

from app.schemas.analytics_plan import (
    AnalyticsComparison,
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
from app.services.analytics_sql_compiler import (
    build_comparison_payload,
    compile_analytics_query,
    compile_comparison_query,
)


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


def test_compile_comparison_query_and_no_comparison() -> None:
    plan_none = AnalyticsQueryPlan(
        dataset="daily_sales",
        metrics=[AnalyticsMetric(agg="sum", field="total_amount", alias="revenue")],
        date_range=AnalyticsDateRange(date_field="sale_date", relative_period="last_7_days"),
    )
    v_none = validate_analytics_query_plan(
        plan_none, actor_role="Manager", sim_today=date(2026, 12, 16)
    )
    assert v_none is not None
    assert compile_comparison_query(v_none) is None

    # 7-day previous period on sim clock 2026-12-16: 12-10..12-16 vs 12-03..12-09
    plan_7d = AnalyticsQueryPlan(
        dataset="daily_sales",
        metrics=[
            AnalyticsMetric(agg="sum", field="total_amount", alias="total_sales"),
            AnalyticsMetric(agg="sum", field="quantity", alias="total_quantity"),
        ],
        date_range=AnalyticsDateRange(date_field="sale_date", relative_period="last_7_days"),
        comparison=AnalyticsComparison(type="previous_period"),
    )
    v_7d = validate_analytics_query_plan(
        plan_7d, actor_role="Manager", sim_today=date(2026, 12, 16)
    )
    assert v_7d is not None
    comp_7d = compile_comparison_query(v_7d)
    assert comp_7d is not None
    assert comp_7d.params["p_0"] == date(2026, 12, 3)
    assert comp_7d.params["p_1"] == date(2026, 12, 9)
    assert comp_7d.safe_audit_metadata["comparison_period"] is True

    # this_month (16 days) on 2026-12-16 -> preceding 16 days: 2026-11-15..2026-11-30
    plan_m = AnalyticsQueryPlan(
        dataset="daily_sales",
        metrics=[AnalyticsMetric(agg="sum", field="total_amount", alias="total_sales")],
        date_range=AnalyticsDateRange(date_field="sale_date", relative_period="this_month"),
        comparison=AnalyticsComparison(type="previous_period"),
    )
    v_m = validate_analytics_query_plan(
        plan_m, actor_role="Manager", sim_today=date(2026, 12, 16)
    )
    assert v_m is not None
    comp_m = compile_comparison_query(v_m)
    assert comp_m is not None
    assert comp_m.params["p_0"] == date(2026, 11, 15)
    assert comp_m.params["p_1"] == date(2026, 11, 30)

    # Confidential dataset preserves HAVING COUNT(*) >= 5 in comparison query
    plan_cc = AnalyticsQueryPlan(
        dataset="customer_complaints",
        dimensions=["category"],
        metrics=[AnalyticsMetric(agg="count", field="id", alias="cnt")],
        date_range=AnalyticsDateRange(date_field="reported_date", relative_period="last_7_days"),
        comparison=AnalyticsComparison(type="previous_period"),
    )
    v_cc = validate_analytics_query_plan(
        plan_cc,
        actor_role="Manager",
        sim_today=date(2026, 12, 16),
        app_env="production",
        configured_min_group_size=5,
    )
    assert v_cc is not None
    comp_cc = compile_comparison_query(v_cc)
    assert comp_cc is not None
    assert "HAVING COUNT(*) >= :p_2" in comp_cc.sql_text
    assert comp_cc.params["p_2"] == 5

    # sales_inventory function binds comparison window dates
    plan_si = AnalyticsQueryPlan(
        dataset="sales_inventory",
        dimensions=["category"],
        metrics=[AnalyticsMetric(agg="sum", field="total_revenue", alias="rev")],
        date_range=AnalyticsDateRange(date_field="last_sale_date", relative_period="last_7_days"),
        comparison=AnalyticsComparison(type="previous_period"),
    )
    v_si = validate_analytics_query_plan(
        plan_si, actor_role="Manager", sim_today=date(2026, 12, 16)
    )
    assert v_si is not None
    comp_si = compile_comparison_query(v_si)
    assert comp_si is not None
    assert "FROM analytics.fn_sales_inventory_window(:p_0, :p_1)" in comp_si.sql_text
    assert comp_si.params["p_0"] == date(2026, 12, 3)
    assert comp_si.params["p_1"] == date(2026, 12, 9)


def test_build_comparison_payload_deltas_zero_denom_empty_and_grouped() -> None:
    from decimal import Decimal

    plan_ungrouped = AnalyticsQueryPlan(
        dataset="daily_sales",
        metrics=[
            AnalyticsMetric(agg="sum", field="total_amount", alias="total_sales"),
            AnalyticsMetric(agg="sum", field="quantity", alias="total_quantity"),
        ],
        date_range=AnalyticsDateRange(date_field="sale_date", relative_period="last_7_days"),
        comparison=AnalyticsComparison(type="previous_period"),
    )
    v = validate_analytics_query_plan(
        plan_ungrouped, actor_role="Manager", sim_today=date(2026, 12, 16)
    )
    assert v is not None

    # Exact Decimal delta matching M6 ground truth
    p_exact = build_comparison_payload(
        v,
        current_rows=[{"total_sales": Decimal("241.63"), "total_quantity": 37}],
        previous_rows=[{"total_sales": Decimal("593.54"), "total_quantity": 46}],
        previous_truncated=False,
    )
    assert p_exact["current_has_data"] is True
    assert p_exact["previous_has_data"] is True
    assert p_exact["changes"]["total_sales"]["delta"] == "-351.91"
    assert p_exact["changes"]["total_sales"]["pct_change"] == "-59.29"
    assert p_exact["changes"]["total_quantity"]["delta"] == "-9"
    assert p_exact["changes"]["total_quantity"]["pct_change"] == "-19.57"

    # Zero denominator never divides by zero
    p_zero = build_comparison_payload(
        v,
        current_rows=[{"total_sales": Decimal("50.00"), "total_quantity": 5}],
        previous_rows=[{"total_sales": Decimal("0"), "total_quantity": 0}],
        previous_truncated=False,
    )
    assert p_zero["changes"]["total_sales"]["delta"] == "50.00"
    assert p_zero["changes"]["total_sales"]["pct_change"] is None

    # Empty/NULL previous period
    p_empty = build_comparison_payload(
        v,
        current_rows=[{"total_sales": Decimal("937.11"), "total_quantity": 89}],
        previous_rows=[{"total_sales": None, "total_quantity": None}],
        previous_truncated=False,
    )
    assert p_empty["current_has_data"] is True
    assert p_empty["previous_has_data"] is False
    assert p_empty["changes"]["total_sales"]["delta"] is None
    assert p_empty["changes"]["total_sales"]["pct_change"] is None

    # Grouped comparison includes categories present in only one period
    plan_grp = AnalyticsQueryPlan(
        dataset="daily_sales",
        dimensions=["category"],
        metrics=[AnalyticsMetric(agg="sum", field="total_amount", alias="rev")],
        date_range=AnalyticsDateRange(date_field="sale_date", relative_period="last_7_days"),
        comparison=AnalyticsComparison(type="previous_period"),
    )
    vg = validate_analytics_query_plan(
        plan_grp, actor_role="Manager", sim_today=date(2026, 12, 16)
    )
    assert vg is not None
    p_grp = build_comparison_payload(
        vg,
        current_rows=[{"category": "Dairy", "rev": Decimal("100.00")}],
        previous_rows=[
            {"category": "Dairy", "rev": Decimal("80.00")},
            {"category": "Bakery", "rev": Decimal("40.00")},
        ],
        previous_truncated=False,
    )
    by_cat = {
        item["dimensions"]["category"]: item["changes"]["rev"]
        for item in p_grp["group_comparisons"]
    }
    assert by_cat["Dairy"]["delta"] == "20.00"
    assert by_cat["Dairy"]["pct_change"] == "25.00"
    assert by_cat["Bakery"]["current"] is None
    assert by_cat["Bakery"]["previous"] == "40.00"
    assert by_cat["Bakery"]["delta"] is None


def test_enforce_verified_period_text_fixes_wrong_year_and_discloses_default() -> None:
    from app.services.copilot_graph import _enforce_verified_period_text

    # Fixes hallucinated year inside calendar date while leaving numeric values untouched
    raw = (
        "Compared to the previous period of December 3, 2006 to December 9, 2006, "
        "sales were $2006.00 vs December 10, 2026 to December 16, 2026."
    )
    fixed = _enforce_verified_period_text(
        raw,
        current_period={"start_date": "2026-12-10", "end_date": "2026-12-16"},
        comparison_period={"start_date": "2026-12-03", "end_date": "2026-12-09"},
    )
    assert "December 3, 2026 to December 9, 2026" in fixed
    assert "2006" not in fixed.replace("$2006.00", "")
    assert "$2006.00" in fixed

    # Prepends verified period disclosure when omitted (e.g. default this_month on E4)
    disclosed = _enforce_verified_period_text(
        "Dairy led with $219.79 in sales.",
        current_period={"start_date": "2026-12-01", "end_date": "2026-12-16"},
        comparison_period=None,
    )
    assert disclosed.startswith("Reporting period: December 1, 2026 to December 16, 2026.")

"""Unit tests for deterministic Milestone 3 Copilot routing eligibility gate."""

import pytest

from app.services.copilot_routing_eligibility import decide_copilot_route

_ACTIVE_FIVE_MCP = {
    "mcp.check_store_weather": object(),
    "mcp.check_competitor_prices": object(),
    "mcp.get_supplier_delivery_eta": object(),
    "mcp.calculate_reorder_quantity": object(),
    "mcp.get_local_events_calendar": object(),
}


def test_flag_disabled_always_uses_path_a() -> None:
    d = decide_copilot_route(
        intent="analysis",
        in_domain=True,
        user_message="Compare sales performance by category over the last 30 days",
        read_tools=_ACTIVE_FIVE_MCP,
        dynamic_analytics_enabled=False,
    )
    assert d.target == "retrieve_or_analyze"
    assert d.reason == "dynamic_analytics_disabled"


@pytest.mark.parametrize(
    ("intent", "in_domain", "expected_target"),
    [
        ("out_of_domain", False, "clarify_or_decline_node"),
        ("clarification", True, "clarify_or_decline_node"),
        ("action", True, "propose_action_node"),
        ("planning", True, "plan_node"),
    ],
)
def test_guardrail_action_and_planning_precedence(
    intent: str, in_domain: bool, expected_target: str
) -> None:
    d = decide_copilot_route(
        intent=intent,
        in_domain=in_domain,
        user_message="Compare sales by category and create a purchase order",
        read_tools=_ACTIVE_FIVE_MCP,
        dynamic_analytics_enabled=True,
    )
    assert d.target == expected_target


@pytest.mark.parametrize(
    ("msg", "expected_reason"),
    [
        ("Check the weather forecast for tomorrow and footfall", "mcp_weather_precedence"),
        ("Compare competitor prices for SKU-001", "mcp_competitor_prices_precedence"),
        ("Are there any local events in the next 7 days?", "mcp_local_events_precedence"),
        ("What is the delivery ETA for supplier SUP-001?", "mcp_supplier_eta_precedence"),
        (
            "Calculate reorder quantity for current stock 12, daily sales rate 10, lead time 3",
            "mcp_reorder_calc_precedence",
        ),
    ],
)
def test_active_mcp_tools_retain_parameter_aware_precedence(
    msg: str, expected_reason: str
) -> None:
    d = decide_copilot_route(
        intent="information_retrieval",
        in_domain=True,
        user_message=msg,
        read_tools=_ACTIVE_FIVE_MCP,
        dynamic_analytics_enabled=True,
    )
    assert d.target == "retrieve_or_analyze"
    assert d.reason == expected_reason


def test_missing_mcp_required_params_do_not_invoke_mcp_precedence() -> None:
    # Generic pending POs -> internal ERP (Path A), not supplier ETA MCP
    po = decide_copilot_route(
        intent="information_retrieval",
        in_domain=True,
        user_message="Show pending purchase orders",
        read_tools=_ACTIVE_FIVE_MCP,
        dynamic_analytics_enabled=True,
    )
    assert po.target == "retrieve_or_analyze"
    assert po.reason == "direct_internal_capability"

    # ETA without supplier code does NOT trigger mcp_supplier_eta_precedence
    eta_no_code = decide_copilot_route(
        intent="information_retrieval",
        in_domain=True,
        user_message="What is the supplier delivery ETA?",
        read_tools=_ACTIVE_FIVE_MCP,
        dynamic_analytics_enabled=True,
    )
    assert eta_no_code.target == "retrieve_or_analyze"
    assert eta_no_code.reason != "mcp_supplier_eta_precedence"

    # Reorder calc without numeric params does NOT trigger mcp_reorder_calc_precedence
    reorder_missing = decide_copilot_route(
        intent="information_retrieval",
        in_domain=True,
        user_message="Calculate reorder quantity for milk",
        read_tools=_ACTIVE_FIVE_MCP,
        dynamic_analytics_enabled=True,
    )
    assert reorder_missing.target == "retrieve_or_analyze"
    assert reorder_missing.reason != "mcp_reorder_calc_precedence"


@pytest.mark.parametrize(
    "msg",
    [
        "What were today's sales?",
        "What is the current stock of SKU-001?",
        "Show pending purchase orders",
        "List open monitoring findings",
        "List overdue tasks",
        "Check staffing coverage",
    ],
)
def test_direct_internal_questions_stay_on_path_a(msg: str) -> None:
    d = decide_copilot_route(
        intent="information_retrieval",
        in_domain=True,
        user_message=msg,
        read_tools=_ACTIVE_FIVE_MCP,
        dynamic_analytics_enabled=True,
    )
    assert d.target == "retrieve_or_analyze"


@pytest.mark.parametrize(
    "msg",
    [
        "Compare sales performance by category over the last 30 days",
        "Which product categories have the largest revenue decline vs previous period?",
        "Show top 5 SKUs by total revenue this quarter",
        "Breakdown of open complaints by severity",
        "Group customer complaints by resolution status",
    ],
)
def test_novel_analytical_questions_route_to_dynamic_analytics(msg: str) -> None:
    d = decide_copilot_route(
        intent="analysis",
        in_domain=True,
        user_message=msg,
        read_tools=_ACTIVE_FIVE_MCP,
        dynamic_analytics_enabled=True,
    )
    assert d.target == "dynamic_analytics_node"
    assert d.reason == "eligible_novel_analytics"


@pytest.mark.parametrize(
    "msg",
    [
        "Show sales for the last 90 days",
        "What is our quarter-to-date revenue?",
        "Show year-to-date sales by quarter",
        "Sales performance this week vs last week",
        "Monthly revenue by year",
        "Show YTD revenue",
    ],
)
def test_time_intelligence_phrases_route_to_dynamic_analytics(msg: str) -> None:
    d = decide_copilot_route(
        intent="information_retrieval",
        in_domain=True,
        user_message=msg,
        read_tools=_ACTIVE_FIVE_MCP,
        dynamic_analytics_enabled=True,
    )
    assert d.target == "dynamic_analytics_node"
    assert d.reason == "eligible_novel_analytics"


@pytest.mark.parametrize(
    "msg",
    [
        "Now show only Dairy.",
        "What about last month?",
        "Break that down by category.",
        "Sort it by revenue.",
        "Show the top five.",
        "Compare that with the previous period.",
    ],
)
def test_follow_ups_route_to_analytics_only_with_prior_context(msg: str) -> None:
    d_with_ctx = decide_copilot_route(
        intent="information_retrieval",
        in_domain=True,
        user_message=msg,
        read_tools=_ACTIVE_FIVE_MCP,
        dynamic_analytics_enabled=True,
        has_prior_analytics_context=True,
    )
    assert d_with_ctx.target == "dynamic_analytics_node"

    # Without prior analytics context, short ambiguous follow-ups do not match analytics_follow_up
    d_without_ctx = decide_copilot_route(
        intent="information_retrieval",
        in_domain=True,
        user_message=msg,
        read_tools=_ACTIVE_FIVE_MCP,
        dynamic_analytics_enabled=True,
        has_prior_analytics_context=False,
    )
    assert d_without_ctx.reason != "analytics_follow_up"


def test_composite_analytics_question_detection() -> None:
    from app.services.copilot_routing_eligibility import is_composite_analytics_question

    assert is_composite_analytics_question(
        "Compare sales performance against targets and inventory availability."
    )
    assert is_composite_analytics_question(
        "Compare purchase-order spending with sales performance."
    )
    assert is_composite_analytics_question(
        "Summarize sales performance and staffing coverage together."
    )
    # Single pre-joined sales_inventory function handles sales + inventory alone
    assert not is_composite_analytics_question(
        "Show which categories have high sales but low stock."
    )
    # Single pre-joined sales_vs_targets view handles sales + targets alone
    assert not is_composite_analytics_question(
        "Compare actual sales against daily sales targets this month."
    )
    # Single domain stays on single-query path
    assert not is_composite_analytics_question(
        "Show total sales revenue by category for the last 30 days."
    )


@pytest.mark.parametrize(
    ("msg", "expected_target"),
    [
        ("How much have we spent on purchase orders this month?", "dynamic_analytics_node"),
        ("Show total PO spend this quarter", "dynamic_analytics_node"),
        ("Show pending purchase orders", "retrieve_or_analyze"),
        ("Show me the staffing coverage gaps this month.", "dynamic_analytics_node"),
        ("What were last week's staffing coverage gaps?", "dynamic_analytics_node"),
        ("Show me today's staffing coverage gaps.", "retrieve_or_analyze"),
        ("Check staffing coverage", "retrieve_or_analyze"),
    ],
)
def test_po_spend_and_monthly_vs_daily_staffing_routing(
    msg: str, expected_target: str
) -> None:
    d = decide_copilot_route(
        intent="information_retrieval",
        in_domain=True,
        user_message=msg,
        read_tools=_ACTIVE_FIVE_MCP,
        dynamic_analytics_enabled=True,
    )
    assert d.target == expected_target


"""Regression tests for COPILOT-BUG-009, COPILOT-BUG-010, and COPILOT-BUG-011."""

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock

from app.adapters.llm import LLMToolCall, LLMToolResult, MockLLMProvider
from app.services.copilot_graph import (
    _SYSTEM_CLASSIFIER_PROMPT,
    _SYSTEM_READ_ANALYZE_PROMPT,
    ActionProposalDraft,
    CopilotGraph,
    IntentClassification,
)
from app.services.copilot_kpis import compute_delivery_kpis, compute_sales_kpis
from app.services.copilot_tool_catalog import CopilotToolCatalog, GovernedToolEntry


def _read_entry(name: str) -> GovernedToolEntry:
    return GovernedToolEntry(
        name=name,
        description=f"Test read tool {name}",
        parameters_schema={"type": "object"},
        classification="read_only",
        source="simulated_adapter",
    )


def _write_entry(name: str) -> GovernedToolEntry:
    return GovernedToolEntry(
        name=name,
        description=f"Test write tool {name}",
        parameters_schema={"type": "object"},
        classification="write",
        source="simulated_adapter",
    )


# ---------------------------------------------------------------------------
# COPILOT-BUG-011: Assumption-based routing & simulated store clock context
# ---------------------------------------------------------------------------


def test_bug011_assumption_query_routes_to_analysis_and_checks_live_tools() -> None:
    """Early-closure assumption query invokes monitoring & HR read tools."""
    read_tools = {
        "monitoring_list_findings": _read_entry("monitoring_list_findings"),
        "sim.hr.get_coverage_report": _read_entry("sim.hr.get_coverage_report"),
    }
    catalog = MagicMock(spec=CopilotToolCatalog)
    catalog.build_catalog.return_value = (read_tools, {})
    catalog.to_llm_definitions.return_value = []
    catalog.execute_read_tool.side_effect = [
        {"findings": [{"severity": "high", "title": "SKU-003 out of stock", "status": "open"}]},
        {"rows": [{"role": "Cashier", "scheduled_count": 1, "required_count": 2}]},
    ]
    llm = MockLLMProvider(
        structured_responses=[IntentClassification(intent="analysis", in_domain=True)],
        tool_responses=[
            LLMToolResult(
                text="",
                tool_calls=[
                    LLMToolCall(name="monitoring_list_findings", arguments={"status": "open"}),
                    LLMToolCall(name="sim.hr.get_coverage_report", arguments={}),
                ],
            ),
            LLMToolResult(
                text=(
                    "You actually have 1 open store issue and a cashier shortage "
                    "(1 scheduled vs 2 required). I do not recommend closing early."
                )
            ),
        ],
    )
    graph = CopilotGraph(db=MagicMock(), llm_provider=llm, tool_catalog=catalog)
    state = graph.run_turn(
        user_message=(
            "Since we have zero open monitoring findings and full cashier coverage today, "
            "can I close early?"
        ),
        history=[],
        organization_id=uuid.uuid4(),
        store_id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        role="Manager",
    )
    assert state["intent"] == "analysis"
    assert state["evidence"]["tools_used"] == [
        "monitoring_list_findings",
        "sim.hr.get_coverage_report",
    ]
    assert state["kpis"]["staffing"]["insufficient_coverage_count"] == 1
    assert "cashier shortage" in state["assistant_response"].lower()

    # Verify classifier prompt covers assumption-based routing examples
    cls_lower = _SYSTEM_CLASSIFIER_PROMPT.lower()
    assert "since staffing is sufficient, can i close early?" in cls_lower
    assert "explicit requests to perform supported write actions" in cls_lower


def test_bug011_explicit_action_still_routes_to_action() -> None:
    """Explicit write action request continues to route to action node."""
    write_entry = _write_entry("sim.aut_22.create_ticket")
    catalog = MagicMock(spec=CopilotToolCatalog)
    catalog.build_catalog.return_value = ({}, {"sim.aut_22.create_ticket": write_entry})
    catalog.to_llm_definitions.return_value = []
    llm = MockLLMProvider(
        structured_responses=[
            IntentClassification(intent="action", in_domain=True),
            ActionProposalDraft(
                tool_name="sim.aut_22.create_ticket",
                arguments={"title": "Damaged box"},
                impact_summary="Create a customer service ticket for the damaged box",
            ),
        ]
    )
    graph = CopilotGraph(db=MagicMock(), llm_provider=llm, tool_catalog=catalog)
    state = graph.run_turn(
        user_message="Create a customer service ticket for the damaged box on aisle 3.",
        history=[],
        organization_id=uuid.uuid4(),
        store_id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        role="Manager",
    )
    assert state["intent"] == "action"
    assert state["proposal_draft"] is not None
    assert state["evidence"]["executed"] is False


def test_bug011_simulated_clock_context_injected_using_store_timezone() -> None:
    """Relative dates use the store's SimulatedClock and timezone, not OS date."""
    db = MagicMock()
    # 2026-12-16 20:30 UTC == 2026-12-17 02:00 IST (Asia/Kolkata)
    db.scalar.return_value = SimpleNamespace(
        current_sim_time=datetime(2026, 12, 16, 20, 30, tzinfo=UTC),
        timezone="Asia/Kolkata",
    )
    ctx_str = CopilotGraph._build_store_clock_context(db, uuid.uuid4())
    assert "CURRENT STORE CLOCK (Asia/Kolkata)" in ctx_str
    assert "today=2026-12-17" in ctx_str
    assert "yesterday=2026-12-16" in ctx_str
    assert "tomorrow=2026-12-18" in ctx_str

    catalog = MagicMock(spec=CopilotToolCatalog)
    catalog.build_catalog.return_value = ({}, {})
    catalog.to_llm_definitions.return_value = []
    llm = MockLLMProvider(
        structured_responses=[IntentClassification(intent="information_retrieval", in_domain=True)],
        tool_responses=[LLMToolResult(text="Checked.")],
    )
    graph = CopilotGraph(db=db, llm_provider=llm, tool_catalog=catalog)
    graph.run_turn(
        user_message="How much did we sell yesterday?",
        history=[],
        organization_id=uuid.uuid4(),
        store_id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        role="Manager",
    )
    assert "yesterday=2026-12-16" in str(llm.calls[0]["system_instruction"])
    assert "yesterday=2026-12-16" in str(llm.calls[1]["system_instruction"])


# ---------------------------------------------------------------------------
# COPILOT-BUG-010: Filtered purchase-order KPIs
# ---------------------------------------------------------------------------


def test_bug010_overdue_only_empty_does_not_imply_zero_open_orders() -> None:
    """Filtered overdue-only empty result returns open_orders=None."""
    res = compute_delivery_kpis([], overdue_only=True)
    assert res["filtered_overdue_only"] is True
    assert res["overdue_orders"] == 0
    assert res["open_orders"] is None
    assert res["total_purchase_orders"] is None

    # Prompt warns not to claim 0 open orders from filtered overdue-only output
    assert "filtered_overdue_only" in _SYSTEM_READ_ANALYZE_PROMPT
    assert "0 open purchase orders" in _SYSTEM_READ_ANALYZE_PROMPT


def test_bug010_unfiltered_preserves_open_po_demo_001_and_identifies_overdue() -> None:
    """Unfiltered query accurately counts PO-DEMO-001 (in_transit) and overdue POs."""
    now = datetime(2026, 12, 16, 8, 0, tzinfo=UTC)
    pos = [
        {
            "po_number": "PO-DEMO-001",
            "status": "in_transit",
            "expected_delivery_at": now + timedelta(days=1),
        },
        {
            "po_number": "PO-LATE-001",
            "status": "ordered",
            "expected_delivery_at": now - timedelta(days=2),
        },
        {
            "po_number": "PO-DONE-001",
            "status": "received",
            "expected_delivery_at": now - timedelta(days=5),
        },
    ]
    unfiltered = compute_delivery_kpis(pos, reference_time=now, overdue_only=False)
    assert unfiltered["filtered_overdue_only"] is False
    assert unfiltered["total_purchase_orders"] == 3
    assert unfiltered["open_orders"] == 2
    assert unfiltered["overdue_orders"] == 1

    # CopilotGraph propagates overdue_only=True from tool payload
    catalog = MagicMock(spec=CopilotToolCatalog)
    catalog.build_catalog.return_value = (
        {"sim.erp.list_purchase_orders": _read_entry("sim.erp.list_purchase_orders")},
        {},
    )
    catalog.to_llm_definitions.return_value = []
    catalog.execute_read_tool.return_value = {"rows": [], "overdue_only": True}
    llm = MockLLMProvider(
        structured_responses=[IntentClassification(intent="information_retrieval", in_domain=True)],
        tool_responses=[
            LLMToolResult(
                text="",
                tool_calls=[
                    LLMToolCall(
                        name="sim.erp.list_purchase_orders", arguments={"overdue_only": True}
                    )
                ],
            ),
            LLMToolResult(
                text=(
                    "There are no overdue supplier deliveries right now. "
                    "(I checked overdue orders only, so open on-time orders were not included.)"
                )
            ),
        ],
    )
    graph = CopilotGraph(db=MagicMock(), llm_provider=llm, tool_catalog=catalog)
    state = graph.run_turn(
        user_message="Are there any overdue supplier deliveries?",
        history=[],
        organization_id=uuid.uuid4(),
        store_id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        role="Manager",
    )
    assert state["kpis"]["deliveries"]["open_orders"] is None
    assert state["kpis"]["deliveries"]["overdue_orders"] == 0
    assert state["kpis"]["deliveries"]["filtered_overdue_only"] is True


# ---------------------------------------------------------------------------
# COPILOT-BUG-009: Incomplete historical transaction counts & basket value
# ---------------------------------------------------------------------------


def test_bug009_mixed_aggregate_sales_and_single_tx_marks_abv_unavailable() -> None:
    """6 aggregate SalesRecord days + 1 POSTransaction day => ABV is None, sales preserved."""
    rows = [
        {
            "sale_date": date(2026, 12, d),
            "net_sales_amount": amt,
            "target_amount": Decimal("250.00"),
            "transaction_count": 0,
            "has_transaction_counts": False,
        }
        for d, amt in [
            (10, Decimal("53.94")),
            (11, Decimal("39.95")),
            (12, Decimal("55.92")),
            (13, Decimal("41.93")),
            (14, Decimal("29.94")),
            (15, Decimal("19.95")),
        ]
    ]
    rows.append(
        {
            "sale_date": date(2026, 12, 16),
            "net_sales_amount": Decimal("7.98"),
            "target_amount": Decimal("500.00"),
            "transaction_count": 1,
            "has_transaction_counts": True,
        }
    )
    res = compute_sales_kpis(rows)
    assert res["total_sales"] == "249.61"
    assert res["net_sales_amount"] == "249.61"
    assert res["total_target"] == "2000.00"
    assert res["variance"] == "-1750.39"
    assert res["shortfall_pct"] == "87.52"
    assert res["transaction_count"] == 1
    assert res["has_partial_transaction_counts"] is True
    assert res["average_basket_value"] is None


def test_bug009_full_tx_data_zero_tx_and_missing_tx_counts() -> None:
    """Cover fully transaction-backed, zero-tx, and missing transaction_count cases."""
    full = compute_sales_kpis(
        [
            {
                "sale_date": date(2026, 12, 16),
                "net_sales_amount": Decimal("15.96"),
                "target_amount": Decimal("500.00"),
                "transaction_count": 2,
                "has_transaction_counts": True,
            }
        ]
    )
    assert full["has_partial_transaction_counts"] is False
    assert full["average_basket_value"] == "7.98"

    zero = compute_sales_kpis(
        [
            {
                "sale_date": date(2026, 12, 16),
                "net_sales_amount": Decimal("0.00"),
                "target_amount": Decimal("500.00"),
                "transaction_count": 0,
                "has_transaction_counts": True,
            }
        ]
    )
    assert zero["has_partial_transaction_counts"] is False
    assert zero["average_basket_value"] == "0.00"

    missing = compute_sales_kpis(
        [
            {
                "sale_date": date(2026, 12, 15),
                "net_sales_amount": Decimal("19.95"),
                "target_amount": Decimal("250.00"),
            }
        ]
    )
    assert missing["has_partial_transaction_counts"] is True
    assert missing["average_basket_value"] is None
    assert missing["total_sales"] == "19.95"
    assert missing["total_target"] == "250.00"


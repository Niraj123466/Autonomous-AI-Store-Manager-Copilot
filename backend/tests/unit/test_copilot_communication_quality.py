"""Tests for Milestone 1: Copilot Simple-English communication quality."""

import uuid
from unittest.mock import MagicMock

import pytest

from app.adapters.exceptions import CopilotValidationError, LLMProviderError
from app.adapters.llm import LLMToolCall, LLMToolResult, MockLLMProvider
from app.services.copilot_graph import (
    _SYSTEM_ACTION_PROPOSAL_PROMPT,
    _SYSTEM_CLASSIFIER_PROMPT,
    _SYSTEM_PLAN_PROMPT,
    _SYSTEM_READ_ANALYZE_PROMPT,
    ActionProposalDraft,
    CopilotGraph,
    IntentClassification,
)
from app.services.copilot_guardrails import check_domain_and_excluded_activities
from app.services.copilot_tool_catalog import CopilotToolCatalog, GovernedToolEntry
from app.services.copilot_tool_executor import CopilotToolExecutor

_INTERNAL_TERMS = (
    "retrieved facts",
    "assumptions / missing data",
    "required a/h approvals",
    "h-type approval",
    "5+5 scope",
    "sim.aut_",
    "sim.pos.",
    "sim.wms.",
    "sim.hr.",
    "sim.erp.",
    "authorized write catalog",
    "traceback",
)


def _make_graph(
    llm: MockLLMProvider,
    read_tools: dict | None = None,
    write_tools: dict | None = None,
) -> CopilotGraph:
    catalog = MagicMock(spec=CopilotToolCatalog)
    catalog.build_catalog.return_value = (read_tools or {}, write_tools or {})
    catalog.to_llm_definitions.return_value = []
    return CopilotGraph(db=MagicMock(), llm_provider=llm, tool_catalog=catalog)


def _run(graph: CopilotGraph, message: str) -> dict:
    return graph.run_turn(
        user_message=message,
        history=[],
        organization_id=uuid.uuid4(),
        store_id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        role="Manager",
    )


def _assert_plain_english(text: str) -> None:
    lowered = text.lower()
    for term in _INTERNAL_TERMS:
        assert term not in lowered, f"Found technical term {term!r} in response: {text!r}"


def test_prompts_enforce_simple_english_and_remove_backend_headings() -> None:
    """All response-generating prompts enforce plain supermarket English."""
    for prompt in (_SYSTEM_READ_ANALYZE_PROMPT, _SYSTEM_PLAN_PROMPT):
        lowered = prompt.lower()
        assert "store issues" in lowered
        assert "available stock" in lowered
        assert "staff shortage" in lowered
        assert "difference from target" in lowered
        assert "what i found" in lowered
        assert "manager approval" in lowered
        assert "store problems" in lowered
        assert "simple, natural, professional english" in lowered
        assert "never expose internal tool names" in lowered

    assert "1) retrieved facts" not in _SYSTEM_PLAN_PROMPT.lower()
    assert "(3) recommended steps & required a/h approvals" not in _SYSTEM_PLAN_PROMPT.lower()
    assert "no technical terms" in _SYSTEM_CLASSIFIER_PROMPT.lower()
    assert "simple, clear english" in _SYSTEM_ACTION_PROPOSAL_PROMPT.lower()


def test_sales_inventory_staffing_and_summary_responses() -> None:
    """Scenarios 1-4: sales, inventory, staffing, and summary flows pass plain-English context."""
    scenarios = [
        (
            "What are today's sales?",
            "information_retrieval",
            "sim.pos.get_daily_summary",
            {"rows": [{"total_sales": 200, "target_amount": 500, "transaction_count": 10}]},
            (
                "Today's sales are $200 against a target of $500. "
                "You are $300 below your daily target."
            ),
            "sales",
        ),
        (
            "Is Demo Product 03 in stock?",
            "information_retrieval",
            "sim.wms.list_inventory",
            {"rows": [{"sku_code": "SKU-03", "on_hand_quantity": 0, "available_quantity": 0}]},
            "Demo Product 03 is out of stock. No units are currently available.",
            "inventory",
        ),
        (
            "Do we have enough cashiers today?",
            "information_retrieval",
            "sim.hr.get_coverage_report",
            {"rows": [{"role": "cashier", "scheduled_count": 1, "required_count": 2}]},
            "Only 1 cashier is scheduled, but 2 are needed. You are short by 1 cashier.",
            "staffing",
        ),
        (
            "Give me a summary of how the store is doing.",
            "planning",
            "sim.pos.get_daily_summary",
            {"rows": [{"total_sales": 200, "target_amount": 500, "transaction_count": 10}]},
            (
                "Sales are $300 below target today. Check low-stock items first. "
                "No changes have been made yet."
            ),
            "sales",
        ),
    ]

    for question, intent, tool_name, tool_payload, reply, expected_kpi in scenarios:
        read_entry = GovernedToolEntry(
            name=tool_name,
            description="Store read option",
            parameters_schema={"type": "object"},
            classification="read_only",
            source="simulated_adapter",
        )
        catalog = MagicMock(spec=CopilotToolCatalog)
        catalog.build_catalog.return_value = ({tool_name: read_entry}, {})
        catalog.to_llm_definitions.return_value = []
        catalog.execute_read_tool.return_value = tool_payload

        llm = MockLLMProvider(
            structured_responses=[IntentClassification(intent=intent, in_domain=True)],
            tool_responses=[
                LLMToolResult(text="", tool_calls=[LLMToolCall(name=tool_name, arguments={})]),
                LLMToolResult(text=reply),
            ],
        )
        graph = CopilotGraph(db=MagicMock(), llm_provider=llm, tool_catalog=catalog)
        state = _run(graph, question)

        assert state["assistant_response"] == reply
        _assert_plain_english(state["assistant_response"])
        assert expected_kpi in state["kpis"]
        # Confirm backend framing labels were replaced with plain-English context labels
        tool_calls = [c for c in llm.calls if c["method"] == "generate_with_tools"]
        last_tool_msg = tool_calls[-1]["messages"][-1].content  # type: ignore[index]
        assert "Calculated store figures:" in last_tool_msg
        assert "Deterministic backend KPIs:" not in last_tool_msg


def test_historical_data_unavailable_uses_plain_context_and_fallback() -> None:
    """Scenario 5: Empty historical data surfaces plainly without backend framing."""
    read_entry = GovernedToolEntry(
        name="sim.pos.get_daily_summary",
        description="Daily sales",
        parameters_schema={"type": "object"},
        classification="read_only",
        source="simulated_adapter",
    )
    catalog = MagicMock(spec=CopilotToolCatalog)
    catalog.build_catalog.return_value = ({"sim.pos.get_daily_summary": read_entry}, {})
    catalog.to_llm_definitions.return_value = []
    catalog.execute_read_tool.return_value = {"rows": []}

    llm = MockLLMProvider(
        structured_responses=[IntentClassification(intent="information_retrieval", in_domain=True)],
        tool_responses=[
            LLMToolResult(
                text="",
                tool_calls=[LLMToolCall(name="sim.pos.get_daily_summary", arguments={})],
            ),
            LLMToolResult(text=""),
        ],
    )
    graph = CopilotGraph(db=MagicMock(), llm_provider=llm, tool_catalog=catalog)
    state = _run(graph, "What were sales 2 years ago?")

    _assert_plain_english(state["assistant_response"])
    assert "do not have a summary ready yet" in state["assistant_response"].lower()
    tool_calls = [c for c in llm.calls if c["method"] == "generate_with_tools"]
    last_tool_msg = tool_calls[-1]["messages"][-1].content  # type: ignore[index]
    assert "No data available from:" in last_tool_msg
    assert "Missing/empty data sources:" not in last_tool_msg


def test_missing_supplier_error_message_is_plain_english() -> None:
    """Scenario 6: Missing supplier validation error is clear and actionable."""
    db = MagicMock()
    db.scalar.return_value = None
    with pytest.raises(CopilotValidationError) as exc_info:
        CopilotToolExecutor._resolve_supplier_id(db, uuid.uuid4(), {})
    msg = exc_info.value.message
    assert "No active supplier is available" in msg
    assert "supplier_id" not in msg
    _assert_plain_english(msg)

    with pytest.raises(CopilotValidationError) as exc_info2:
        CopilotToolExecutor._resolve_supplier_id(db, uuid.uuid4(), {"supplier_code": "SUP-999"})
    assert "SUP-999" in exc_info2.value.message
    assert "was not found" in exc_info2.value.message
    _assert_plain_english(exc_info2.value.message)


def test_out_of_domain_and_excluded_requests_are_plain_english() -> None:
    """Scenario 7: Out-of-domain and unsupported tasks decline clearly without jargon."""
    ood = check_domain_and_excluded_activities("Write a poem about clouds")
    assert not ood.allowed
    assert ood.reason is not None
    assert "running your store" in ood.reason
    _assert_plain_english(ood.reason)

    excl = check_domain_and_excluded_activities("Run AUT-18 payroll processing")
    assert not excl.allowed
    assert excl.reason is not None
    assert "not supported by this store assistant" in excl.reason
    _assert_plain_english(excl.reason)


def test_unauthorized_tool_and_invalid_params_hide_internal_names() -> None:
    """Scenario 8: Unauthorized or malformed action proposals do not leak tool names or schemas."""
    write_entry = GovernedToolEntry(
        name="sim.aut_22.create_ticket",
        description="Create ticket",
        parameters_schema={
            "type": "object",
            "properties": {"title": {"type": "string"}},
            "required": ["title"],
        },
        classification="write",
        source="simulated_adapter",
    )

    llm_unauth = MockLLMProvider(
        structured_responses=[
            IntentClassification(intent="action", in_domain=True),
            ActionProposalDraft(
                tool_name="mcp.unauthorized_delete",
                arguments={},
                impact_summary="Delete records",
            ),
        ]
    )
    state_unauth = _run(
        _make_graph(llm_unauth, write_tools={"sim.aut_22.create_ticket": write_entry}),
        "Delete data",
    )
    assert state_unauth["proposal_draft"] is None
    assert "not permitted for this store" in state_unauth["assistant_response"]
    assert "mcp.unauthorized_delete" not in state_unauth["assistant_response"]
    _assert_plain_english(state_unauth["assistant_response"])

    llm_bad_args = MockLLMProvider(
        structured_responses=[
            IntentClassification(intent="action", in_domain=True),
            ActionProposalDraft(
                tool_name="sim.aut_22.create_ticket",
                arguments={},
                impact_summary="Create ticket",
            ),
        ]
    )
    state_bad = _run(
        _make_graph(llm_bad_args, write_tools={"sim.aut_22.create_ticket": write_entry}),
        "Open ticket",
    )
    assert state_bad["proposal_draft"] is None
    assert "required details are missing or invalid" in state_bad["assistant_response"]
    _assert_plain_english(state_bad["assistant_response"])


def test_action_requiring_manager_approval_is_plain_english() -> None:
    """Scenario 9: Actions requiring manager approval explain next steps clearly."""
    write_entry = GovernedToolEntry(
        name="sim.aut_12.create_requisition",
        description="Create requisition",
        parameters_schema={"type": "object"},
        classification="write",
        source="simulated_adapter",
    )
    llm = MockLLMProvider(
        structured_responses=[
            IntentClassification(intent="action", in_domain=True),
            ActionProposalDraft(
                tool_name="sim.aut_12.create_requisition",
                arguments={"sku_code": "SKU-01", "requested_quantity": 20},
                impact_summary="Order 20 units of Demo Product 01 from the supplier",
            ),
        ]
    )
    state = _run(
        _make_graph(llm, write_tools={"sim.aut_12.create_requisition": write_entry}),
        "Order 20 units",
    )
    resp = state["assistant_response"]
    assert state["proposal_draft"] is not None
    assert state["proposal_draft"]["requires_h_approval"] is True
    assert "Manager approval will also be required" in resp
    assert "No changes have been made yet." in resp
    _assert_plain_english(resp)

    # Also verify fallback message when no structured action draft is returned
    llm_fallback = MockLLMProvider(
        structured_responses=[
            IntentClassification(intent="action", in_domain=True),
            LLMProviderError("MockLLMProvider has no structured response configured."),
        ]
    )
    state_fb = _run(
        _make_graph(llm_fallback, write_tools={"sim.aut_12.create_requisition": write_entry}),
        "Order 20",
    )
    assert "confirmation" in state_fb["assistant_response"].lower()
    assert "manager approval" in state_fb["assistant_response"].lower()
    assert "No changes have been made yet." in state_fb["assistant_response"]
    _assert_plain_english(state_fb["assistant_response"])

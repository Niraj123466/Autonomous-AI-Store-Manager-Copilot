"""Regression tests for COPILOT-BUG-001 through COPILOT-BUG-008."""

import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from app.adapters.llm import MockLLMProvider
from app.models.action_proposal import ActionProposal
from app.services.copilot_graph import (
    _SYSTEM_CLASSIFIER_PROMPT,
    _SYSTEM_READ_ANALYZE_PROMPT,
    ActionProposalDraft,
    CopilotGraph,
    IntentClassification,
)
from app.services.copilot_kpis import compute_inventory_kpis, compute_sales_kpis
from app.services.copilot_tool_catalog import CopilotToolCatalog, GovernedToolEntry
from app.services.copilot_tool_executor import CopilotToolExecutor


def test_bug001_aut30_escalate_task_verifies_escalation_level_and_timestamp() -> None:
    """COPILOT-BUG-001: Verification checks escalation_level increment, not invalid status."""
    store_id = uuid.uuid4()
    org_id = uuid.uuid4()
    task_id = uuid.uuid4()
    user_id = uuid.uuid4()

    prev_task = SimpleNamespace(
        id=task_id,
        store_id=store_id,
        status="open",
        escalation_level=0,
        escalated_at=None,
    )
    escalated_task = SimpleNamespace(
        id=task_id,
        store_id=store_id,
        status="open",
        escalation_level=1,
        escalated_at=datetime(2026, 12, 22, 12, 0, tzinfo=UTC),
    )

    db = MagicMock()
    db.scalar.side_effect = [prev_task, escalated_task]

    proposal = MagicMock(spec=ActionProposal)
    proposal.tool_identifier = "sim.aut_30.escalate_task"
    proposal.validated_arguments_json = {"task_id": str(task_id)}
    proposal.organization_id = org_id
    proposal.store_id = store_id

    entry = GovernedToolEntry(
        name="sim.aut_30.escalate_task",
        description="Escalate task",
        parameters_schema={"type": "object"},
        classification="write",
        source="simulated_adapter",
    )
    executor = CopilotToolExecutor()
    with (
        patch.object(executor, "revalidate_write_tool", return_value=entry),
        patch(
            "app.services.copilot_tool_executor.SimulatedTaskServiceDeskAdapter"
        ) as mock_desk_cls,
    ):
        result = executor.execute_non_h_action(
            db, proposal=proposal, actor_user_id=user_id, actor_role="Manager"
        )
        mock_desk_cls.return_value.update_task.assert_called_once()

    assert result["verified"] is True
    assert result["status"] == "open"
    assert result["escalation_level"] == 1
    assert result["escalated_at"] == "2026-12-22T12:00:00+00:00"


def test_bug002_bug005_bug008_prompts_and_no_double_period() -> None:
    """COPILOT-BUG-002/005/008: Historical, email, best-practice prompts & clean punctuation."""
    cls_lower = _SYSTEM_CLASSIFIER_PROMPT.lower()
    assert "any past date" in cls_lower
    assert "email blasts" in cls_lower
    assert "reducing wastage" in cls_lower

    read_lower = _SYSTEM_READ_ANALYZE_PROMPT.lower()
    assert "matching start_date and end_date" in read_lower
    assert "out_of_stock_unique_skus" in read_lower
    assert "cannot send emails" in read_lower

    # Ensure trailing period in impact_summary does not create ".."
    write_entry = GovernedToolEntry(
        name="sim.aut_22.create_ticket",
        description="Create ticket",
        parameters_schema={"type": "object"},
        classification="write",
        source="simulated_adapter",
    )
    catalog = MagicMock(spec=CopilotToolCatalog)
    catalog.build_catalog.return_value = ({}, {"sim.aut_22.create_ticket": write_entry})
    catalog.to_llm_definitions.return_value = []
    llm = MockLLMProvider(
        structured_responses=[
            IntentClassification(intent="action", in_domain=True),
            ActionProposalDraft(
                tool_name="sim.aut_22.create_ticket",
                arguments={"title": "Cooler warm"},
                impact_summary="Create a service ticket for the warm cooler.",
            ),
        ]
    )
    graph = CopilotGraph(db=MagicMock(), llm_provider=llm, tool_catalog=catalog)
    state = graph.run_turn(
        user_message="Create a ticket for the warm cooler",
        history=[],
        organization_id=uuid.uuid4(),
        store_id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        role="Manager",
    )
    assert ".." not in state["assistant_response"]


def test_bug003_inventory_kpis_include_unique_sku_counts() -> None:
    """COPILOT-BUG-003: Distinct SKU counts separated from warehouse balance row counts."""
    balances = [
        {"sku_code": "SKU-003", "available_quantity": 0, "on_hand_quantity": 0},
        {"sku_code": "SKU-003", "available_quantity": 0, "on_hand_quantity": 0},
        {"sku_code": "SKU-004", "available_quantity": 0, "on_hand_quantity": 0},
        {"sku_code": "SKU-004", "available_quantity": 0, "on_hand_quantity": 0},
        {
            "sku_code": "SKU-002",
            "available_quantity": 10,
            "on_hand_quantity": 10,
            "reorder_level": 20,
        },
        {
            "sku_code": "SKU-002",
            "available_quantity": 15,
            "on_hand_quantity": 15,
            "reorder_level": 20,
        },
        {
            "sku_code": "SKU-009",
            "available_quantity": 20,
            "on_hand_quantity": 20,
            "reorder_level": 30,
        },
    ]
    res = compute_inventory_kpis(balances)
    assert res["out_of_stock_count"] == 4
    assert res["out_of_stock_unique_skus"] == 2
    assert res["below_reorder_count"] == 3
    assert res["below_reorder_unique_skus"] == 2


def test_bug004_sales_kpis_transaction_count_and_basket_value() -> None:
    """COPILOT-BUG-004: transaction_count feeds average_basket_value accurately."""
    res = compute_sales_kpis(
        [
            {
                "sale_date": "2026-12-15",
                "net_sales_amount": "19.95",
                "target_amount": "250.00",
                "transaction_count": 3,
            }
        ]
    )
    assert res["transaction_count"] == 3
    assert res["average_basket_value"] == "6.65"

"""Regression tests for DEF-007 (multi-item actions) and DEF-008 (live approval context)."""

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock

from app.adapters.llm import LLMMessage, LLMToolCall, LLMToolResult, MockLLMProvider
from app.core.deps import AuthenticatedContext
from app.services.copilot_graph import (
    _DATA_ACCURACY_POLICY,
    ActionProposalDraft,
    CopilotGraph,
    IntentClassification,
    detect_remaining_requested_items,
)
from app.services.copilot_service import CopilotService
from app.services.copilot_tool_catalog import CopilotToolCatalog, GovernedToolEntry


def _write_entry(name: str) -> GovernedToolEntry:
    return GovernedToolEntry(
        name=name,
        description=f"Test write tool {name}",
        parameters_schema={
            "type": "object",
            "properties": {
                "sku_code": {"type": "string"},
                "supplier_code": {"type": "string"},
                "requested_quantity": {"type": "integer"},
                "reason": {"type": "string"},
            },
            "required": ["sku_code", "supplier_code", "requested_quantity"],
        },
        classification="write",
        source="simulated_adapter",
    )


def _read_entry(name: str) -> GovernedToolEntry:
    return GovernedToolEntry(
        name=name,
        description=f"Test read tool {name}",
        parameters_schema={"type": "object"},
        classification="read_only",
        source="simulated_adapter",
    )


def _make_ctx(org_id: uuid.UUID, store_id: uuid.UUID) -> AuthenticatedContext:
    user = SimpleNamespace(
        id=uuid.uuid4(),
        role="Manager",
        organization_id=org_id,
        store_id=store_id,
    )
    session = SimpleNamespace(id=uuid.uuid4())
    return AuthenticatedContext(user=user, session=session)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# DEF-007: Deterministic multi-item detection & partial proposal disclosure
# ---------------------------------------------------------------------------


def test_def007_two_products_detected_even_without_llm_remaining_items() -> None:
    """Two products in one turn drafts first item, flags second item, keeps HApproval."""
    write_tools = {"sim.aut_12.create_requisition": _write_entry("sim.aut_12.create_requisition")}
    catalog = MagicMock(spec=CopilotToolCatalog)
    catalog.build_catalog.return_value = ({}, write_tools)
    catalog.to_llm_definitions.return_value = []

    llm = MockLLMProvider(
        structured_responses=[
            IntentClassification(intent="action", in_domain=True),
            ActionProposalDraft(
                tool_name="sim.aut_12.create_requisition",
                arguments={
                    "sku_code": "SKU-003",
                    "supplier_code": "SUP-001",
                    "requested_quantity": 100,
                    "reason": "Restock out-of-stock item",
                },
                impact_summary="Create a purchase requisition for 100 units of Demo Product 03",
                # Intentionally omit remaining_items to verify deterministic fallback
            ),
        ],
    )
    graph = CopilotGraph(db=MagicMock(), llm_provider=llm, tool_catalog=catalog)
    state = graph.run_turn(
        user_message=(
            "Reorder 100 items of both Demo Product 03 and Demo Product 04 from FreshValley."
        ),
        history=[],
        organization_id=uuid.uuid4(),
        store_id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        role="Manager",
    )

    assert state["proposal_draft"] is not None
    assert state["proposal_draft"]["tool_identifier"] == "sim.aut_12.create_requisition"
    assert state["proposal_draft"]["validated_arguments_json"]["sku_code"] == "SKU-003"
    assert state["proposal_draft"]["requires_h_approval"] is True
    assert state["evidence"]["partial_proposal"] is True
    assert state["evidence"]["remaining_items"] == ["Demo Product 04"]

    resp = state["assistant_response"]
    assert "only one action proposal at a time" in resp.lower()
    assert "SKU-003" in resp
    assert "Demo Product 04" in resp
    assert "NOT been drafted or ordered yet" in resp
    assert "Manager approval will also be required" in resp
    assert "No changes have been made yet" in resp
    assert "both purchase orders" not in resp.lower()


def test_def007_single_product_action_unchanged() -> None:
    """Single product mention (even with matching SKU code) does not trigger partial warning."""
    drafted, remaining = detect_remaining_requested_items(
        "Reorder 50 units of Demo Product 03 (SKU-003) from FreshValley.",
        {"sku_code": "SKU-003", "supplier_code": "SUP-001", "requested_quantity": 50},
        llm_remaining_items=[],
    )
    assert drafted == "SKU-003"
    assert remaining == []


def test_def007_single_product_graph_turn_keeps_h_approval() -> None:
    """Single-product action flow still creates normal proposal with mandatory HApproval."""
    write_tools = {"sim.aut_12.create_requisition": _write_entry("sim.aut_12.create_requisition")}
    catalog = MagicMock(spec=CopilotToolCatalog)
    catalog.build_catalog.return_value = ({}, write_tools)
    catalog.to_llm_definitions.return_value = []

    llm = MockLLMProvider(
        structured_responses=[
            IntentClassification(intent="action", in_domain=True),
            ActionProposalDraft(
                tool_name="sim.aut_12.create_requisition",
                arguments={
                    "sku_code": "SKU-003",
                    "supplier_code": "SUP-001",
                    "requested_quantity": 25,
                },
                impact_summary="Create a purchase requisition for 25 units of Demo Product 03",
            ),
        ],
    )
    graph = CopilotGraph(db=MagicMock(), llm_provider=llm, tool_catalog=catalog)
    state = graph.run_turn(
        user_message="Reorder 25 units of Demo Product 03 from FreshValley.",
        history=[],
        organization_id=uuid.uuid4(),
        store_id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        role="Manager",
    )

    assert state["proposal_draft"] is not None
    assert state["proposal_draft"]["requires_h_approval"] is True
    assert state["evidence"].get("partial_proposal") is None
    assert "only one action proposal at a time" not in state["assistant_response"].lower()


# ---------------------------------------------------------------------------
# DEF-008: Live approval / PO status context & inventory lifecycle rules
# ---------------------------------------------------------------------------


def test_def008_build_action_status_context_pending_approval() -> None:
    """Pending HApproval is reported as manager_approval_pending with no inventory added."""
    org_id = uuid.uuid4()
    store_id = uuid.uuid4()
    conv_id = uuid.uuid4()
    proposal_id = uuid.uuid4()
    approval_id = uuid.uuid4()
    ctx = _make_ctx(org_id, store_id)

    proposal = SimpleNamespace(
        id=proposal_id,
        conversation_id=conv_id,
        organization_id=org_id,
        store_id=store_id,
        status="awaiting_h_approval",
        h_approval_request_id=approval_id,
        validated_arguments_json={
            "sku_code": "SKU-003",
            "supplier_code": "SUP-001",
            "requested_quantity": 100,
        },
        impact_summary="Order 100 units of Demo Product 03",
        verification_evidence_json=None,
    )
    approval = SimpleNamespace(
        id=approval_id,
        organization_id=org_id,
        store_id=store_id,
        approval_status="pending",
        execution_status="not_started",
        decision_evidence_json=None,
    )
    db = MagicMock()
    db.scalar.side_effect = [proposal, approval]

    svc = CopilotService(llm_provider=MockLLMProvider())
    result = svc.build_action_status_context(
        db,
        ctx=ctx,
        conversation_id=conv_id,
        store_id=store_id,
        prior_msgs=[SimpleNamespace(action_proposal_id=proposal_id)],  # type: ignore[list-item]
    )

    assert len(result) == 1
    assert result[0]["lifecycle_state"] == "manager_approval_pending"
    assert result[0]["approval_status"] == "pending"
    assert "no order placed and no inventory added" in result[0]["inventory_note"].lower()


def test_def008_build_action_status_context_po_placed_vs_awaiting_vs_received() -> None:
    """PO status accurately distinguishes placed, awaiting delivery, and received goods."""
    org_id = uuid.uuid4()
    store_id = uuid.uuid4()
    conv_id = uuid.uuid4()
    ctx = _make_ctx(org_id, store_id)
    now = datetime.now(UTC)

    cases = [
        ("ordered", "purchase_order_placed", "does not increase", None),
        ("in_transit", "purchase_order_awaiting_delivery", "does not increase", None),
        ("received", "goods_received_inventory_updated", "has been updated", now),
    ]

    svc = CopilotService(llm_provider=MockLLMProvider())
    for po_status, expected_state, expected_phrase, received_at in cases:
        pid = uuid.uuid4()
        aid = uuid.uuid4()
        po_id = uuid.uuid4()
        proposal = SimpleNamespace(
            id=pid,
            conversation_id=conv_id,
            organization_id=org_id,
            store_id=store_id,
            status="completed",
            h_approval_request_id=aid,
            validated_arguments_json={
                "sku_code": "SKU-003",
                "supplier_code": "SUP-001",
                "requested_quantity": 100,
            },
            impact_summary="Order 100 units of Demo Product 03",
            verification_evidence_json={"po_id": str(po_id), "po_number": "PO-TEST-001"},
        )
        approval = SimpleNamespace(
            id=aid,
            organization_id=org_id,
            store_id=store_id,
            approval_status="approved",
            execution_status="completed",
            decision_evidence_json={"po_id": str(po_id), "po_number": "PO-TEST-001"},
        )
        po = SimpleNamespace(
            id=po_id,
            store_id=store_id,
            po_number="PO-TEST-001",
            status=po_status,
            ordered_quantity=100,
            expected_delivery_at=now + timedelta(days=2),
            received_at=received_at,
        )
        db = MagicMock()
        db.scalar.side_effect = [proposal, approval, po]

        result = svc.build_action_status_context(
            db,
            ctx=ctx,
            conversation_id=conv_id,
            store_id=store_id,
            prior_msgs=[SimpleNamespace(action_proposal_id=pid)],  # type: ignore[list-item]
        )
        assert len(result) == 1
        item = result[0]
        assert item["lifecycle_state"] == expected_state
        assert item["purchase_order_number"] == "PO-TEST-001"
        assert item["purchase_order_status"] == po_status
        assert item["ordered_quantity"] == 100
        assert expected_phrase in item["inventory_note"].lower()
        if received_at is not None:
            assert item["received_at"] == received_at.isoformat()


def test_def008_missing_po_and_approval_handled_safely() -> None:
    """Missing approval/PO records and malformed UUIDs never crash context building."""
    org_id = uuid.uuid4()
    store_id = uuid.uuid4()
    conv_id = uuid.uuid4()
    pid = uuid.uuid4()
    ctx = _make_ctx(org_id, store_id)

    proposal = SimpleNamespace(
        id=pid,
        conversation_id=conv_id,
        organization_id=org_id,
        store_id=store_id,
        status="completed",
        h_approval_request_id=uuid.uuid4(),
        validated_arguments_json={"sku_code": "SKU-003", "requested_quantity": 100},
        impact_summary="Order 100 units of Demo Product 03",
        verification_evidence_json={"po_id": "not-a-valid-uuid"},
    )
    db = MagicMock()
    db.scalar.side_effect = [proposal, None]

    svc = CopilotService(llm_provider=MockLLMProvider())
    result = svc.build_action_status_context(
        db,
        ctx=ctx,
        conversation_id=conv_id,
        store_id=store_id,
        prior_msgs=[SimpleNamespace(action_proposal_id=pid)],  # type: ignore[list-item]
    )
    assert len(result) == 1
    assert "purchase_order_status" not in result[0]
    assert "approval_status" not in result[0]


def test_def008_live_action_status_injected_and_erp_policy_present() -> None:
    """Live action status overrides stale assistant text and ERP tools are guided."""
    read_tools = {
        "sim.wms.list_inventory": _read_entry("sim.wms.list_inventory"),
        "sim.erp.list_purchase_orders": _read_entry("sim.erp.list_purchase_orders"),
        "sim.erp.list_requisitions": _read_entry("sim.erp.list_requisitions"),
    }
    catalog = MagicMock(spec=CopilotToolCatalog)
    catalog.build_catalog.return_value = (read_tools, {})
    catalog.to_llm_definitions.return_value = []
    catalog.execute_read_tool.side_effect = [
        {"rows": [{"sku_code": "SKU-003", "available_quantity": 0}]},
        {"rows": [{"po_number": "PO-prop-748", "status": "ordered", "ordered_quantity": 100}]},
    ]

    llm = MockLLMProvider(
        structured_responses=[
            IntentClassification(intent="information_retrieval", in_domain=True)
        ],
        tool_responses=[
            LLMToolResult(
                text="",
                tool_calls=[
                    LLMToolCall(name="sim.wms.list_inventory", arguments={}),
                    LLMToolCall(name="sim.erp.list_purchase_orders", arguments={}),
                ],
            ),
            LLMToolResult(
                text=(
                    "PO-prop-748 for 100 units of Demo Product 03 has been placed and is awaiting "
                    "delivery. Current available stock is still 0 until the goods are received."
                )
            ),
        ],
    )
    graph = CopilotGraph(db=MagicMock(), llm_provider=llm, tool_catalog=catalog)
    state = graph.run_turn(
        user_message="Now how many units are available after restock?",
        history=[
            LLMMessage(
                role="assistant",
                content="Manager approval will also be required. No changes have been made yet.",
            )
        ],
        organization_id=uuid.uuid4(),
        store_id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        role="Manager",
        action_status_context=[
            {
                "proposal_id": str(uuid.uuid4()),
                "lifecycle_state": "purchase_order_placed",
                "purchase_order_number": "PO-prop-748",
                "purchase_order_status": "ordered",
                "ordered_quantity": 100,
                "inventory_note": (
                    "Purchase order has been placed and is NOT yet received; "
                    "available stock does NOT increase until goods are received."
                ),
            }
        ],
    )

    assert state["evidence"]["tools_used"] == [
        "sim.wms.list_inventory",
        "sim.erp.list_purchase_orders",
    ]
    assert "PO-prop-748" in state["assistant_response"]

    # Confirm policy explicitly guides ERP tool invocation and all 7 lifecycle states
    policy_lower = _DATA_ACCURACY_POLICY.lower()
    assert "sim.erp.list_purchase_orders" in policy_lower
    assert "sim.erp.list_requisitions" in policy_lower
    assert "sim.wms.list_inventory" in policy_lower
    assert "purchase order placed" in policy_lower
    assert "goods received" in policy_lower
    assert "inventory updated" in policy_lower
    assert "always overrides" in (
        CopilotGraph._wrapped_action_status_messages(state)[0].content.lower()
    )


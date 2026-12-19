"""Regression tests for Milestone 2: Copilot data accuracy and tool orchestration."""

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.adapters.exceptions import CopilotValidationError
from app.adapters.llm import LLMToolCall, LLMToolResult, MockLLMProvider
from app.adapters.simulated.pos_adapter import SimulatedPOSAdapter
from app.services.copilot_graph import (
    _SYSTEM_CLASSIFIER_PROMPT,
    _SYSTEM_PLAN_PROMPT,
    _SYSTEM_READ_ANALYZE_PROMPT,
    ActionProposalDraft,
    CopilotGraph,
    IntentClassification,
)
from app.services.copilot_kpis import (
    compute_inventory_kpis,
    compute_sales_kpis,
    detect_sales_discrepancies,
)
from app.services.copilot_tool_catalog import CopilotToolCatalog, GovernedToolEntry
from app.services.copilot_tool_executor import CopilotToolExecutor


def _run_graph(
    graph: CopilotGraph,
    message: str,
) -> dict:
    return graph.run_turn(
        user_message=message,
        history=[],
        organization_id=uuid.uuid4(),
        store_id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        role="Manager",
    )


def _read_entry(name: str) -> GovernedToolEntry:
    return GovernedToolEntry(
        name=name,
        description=f"Test tool {name}",
        parameters_schema={"type": "object"},
        classification="read_only",
        source="simulated_adapter",
    )


def test_sales_kpis_zero_sales_and_net_sales_amount_field() -> None:
    """Scenarios 1 & 2: net_sales_amount=0 gives 100% shortfall; 7.98 gives 98.40% shortfall."""
    zero_res = compute_sales_kpis(
        [
            {
                "sale_date": date(2026, 12, 22),
                "gross_sales_amount": Decimal("0.00"),
                "returns_amount": Decimal("0.00"),
                "net_sales_amount": Decimal("0.00"),
                "target_amount": Decimal("500.00"),
            }
        ]
    )
    assert zero_res["total_sales"] == "0.00"
    assert zero_res["net_sales_amount"] == "0.00"
    assert zero_res["total_target"] == "500.00"
    assert zero_res["variance"] == "-500.00"
    assert zero_res["shortfall_pct"] == "100.00"
    assert zero_res["shortfall"] is True

    # Regression for the reported bug: POS returned net_sales_amount=7.98, target=500
    pos_res = compute_sales_kpis(
        [
            {
                "sale_date": date(2026, 12, 22),
                "gross_sales_amount": Decimal("7.98"),
                "returns_amount": Decimal("0.00"),
                "net_sales_amount": Decimal("7.98"),
                "target_amount": Decimal("500.00"),
                "shortfall_pct": Decimal("98.40"),
            }
        ]
    )
    assert pos_res["total_sales"] == "7.98"
    assert pos_res["variance"] == "-492.02"
    assert pos_res["variance_pct"] == "-98.40"
    assert pos_res["shortfall_pct"] == "98.40"
    assert pos_res["start_date"] == "2026-12-22"
    assert pos_res["end_date"] == "2026-12-22"


def test_sales_discrepancy_and_missing_target_detection() -> None:
    """Scenario 2: Conflicting totals or missing targets are flagged explicitly."""
    rows = [
        {
            "sale_date": date(2026, 12, 21),
            "net_sales_amount": Decimal("100.00"),
            "target_amount": Decimal("500.00"),
        },
        {
            "sale_date": date(2026, 12, 22),
            "net_sales_amount": Decimal("7.98"),
            "target_amount": None,
        },
    ]
    kpis = compute_sales_kpis(rows)
    assert kpis["total_sales"] == "107.98"
    notes = detect_sales_discrepancies(rows, kpis)
    assert any("do not have a sales target" in n for n in notes)

    # Artificial conflicting total is caught
    bad_kpis = {**kpis, "total_sales": "0.00"}
    bad_notes = detect_sales_discrepancies(rows, bad_kpis)
    assert any("sum to 107.98" in n and "0.00" in n for n in bad_notes)


def test_pos_timezone_local_date_helper() -> None:
    """Scenario 1: Store timezone determines the local sale date boundary."""
    from zoneinfo import ZoneInfo

    utc_dt = datetime(2026, 12, 21, 20, 30, tzinfo=UTC)
    assert SimulatedPOSAdapter._tx_local_date(utc_dt, UTC) == date(2026, 12, 21)
    assert SimulatedPOSAdapter._tx_local_date(utc_dt, ZoneInfo("Asia/Kolkata")) == date(
        2026, 12, 22
    )


def test_exact_date_historical_sales_schema_and_empty_range_metadata() -> None:
    """Scenario 3: sim.pos.get_daily_summary exposes start_date/end_date & reports availability."""
    tools = {t.name: t for t in CopilotToolCatalog._simulated_read_tools()}
    pos_schema = tools["sim.pos.get_daily_summary"].parameters_schema
    assert "start_date" in pos_schema["properties"]
    assert "end_date" in pos_schema["properties"]

    with pytest.raises(CopilotValidationError):
        CopilotToolCatalog._parse_iso_date("not-a-date", field_name="start_date")

    catalog = MagicMock(spec=CopilotToolCatalog)
    catalog.build_catalog.return_value = (
        {"sim.pos.get_daily_summary": _read_entry("sim.pos.get_daily_summary")},
        {},
    )
    catalog.to_llm_definitions.return_value = []
    catalog.execute_read_tool.return_value = {
        "rows": [],
        "start_date": "2020-01-01",
        "end_date": "2020-01-01",
        "timezone": "UTC",
        "has_records": False,
        "available_date_range": {"min_date": "2026-12-01", "max_date": "2026-12-22"},
    }
    llm = MockLLMProvider(
        structured_responses=[IntentClassification(intent="information_retrieval", in_domain=True)],
        tool_responses=[
            LLMToolResult(
                text="",
                tool_calls=[
                    LLMToolCall(
                        name="sim.pos.get_daily_summary",
                        arguments={"start_date": "2020-01-01", "end_date": "2020-01-01"},
                    )
                ],
            ),
            LLMToolResult(
                text=(
                    "No sales records are available for January 1, 2020. "
                    "Available data covers 2026-12-01 to 2026-12-22."
                )
            ),
        ],
    )
    graph = CopilotGraph(db=MagicMock(), llm_provider=llm, tool_catalog=catalog)
    state = _run_graph(graph, "What were our store sales on January 1, 2020?")

    assert "sim.pos.get_daily_summary" in state["evidence"]["missing_data_sources"]
    avail = state["kpis"]["sales_availability"]
    assert avail["has_records"] is False
    assert avail["available_date_range"] == {"min_date": "2026-12-01", "max_date": "2026-12-22"}
    assert "2020" in state["assistant_response"]


def test_inventory_product_name_resolution_missing_catalog_and_multi_warehouse() -> None:
    """Scenarios 4, 5 & 6: Resolve product/warehouse names, handle missing SKU gracefully."""
    store_id = uuid.uuid4()
    sku_a = SimpleNamespace(
        id=uuid.uuid4(),
        sku_code="SKU-003",
        name="Whole Milk 1L",
        category="Dairy",
        reorder_level=12,
    )
    wh_1 = SimpleNamespace(id=uuid.uuid4(), code="WH-001", name="Main Store")
    wh_2 = SimpleNamespace(id=uuid.uuid4(), code="WH-002", name="Backroom Depot")
    missing_sku_id = uuid.uuid4()

    db = MagicMock()
    db.scalars.side_effect = [
        MagicMock(all=lambda: [sku_a]),
        MagicMock(all=lambda: [wh_1, wh_2]),
    ]

    raw_rows = [
        {
            "sku_id": sku_a.id,
            "warehouse_id": wh_1.id,
            "on_hand_quantity": 0,
            "available_quantity": 0,
        },
        {
            "sku_id": sku_a.id,
            "warehouse_id": wh_2.id,
            "on_hand_quantity": 8,
            "available_quantity": 8,
        },
        {
            "sku_id": missing_sku_id,
            "warehouse_id": wh_1.id,
            "on_hand_quantity": 5,
            "available_quantity": 5,
        },
    ]

    enriched = CopilotToolCatalog._enrich_inventory_rows(db, store_id, raw_rows)
    assert enriched[0]["product_name"] == "Whole Milk 1L"
    assert enriched[0]["warehouse_name"] == "Main Store"
    assert enriched[0]["stock_status"] == "out_of_stock"
    assert enriched[0]["catalog_missing"] is False

    assert enriched[1]["product_name"] == "Whole Milk 1L"
    assert enriched[1]["warehouse_name"] == "Backroom Depot"
    assert enriched[1]["stock_status"] == "low_stock"
    assert enriched[1]["reorder_level"] == 12

    # Missing product catalog record: never invent a name
    assert enriched[2]["product_name"] is None
    assert enriched[2]["catalog_missing"] is True
    assert enriched[2]["stock_status"] == "low_stock"

    inv_kpis = compute_inventory_kpis(enriched)
    assert inv_kpis["out_of_stock_count"] == 1
    assert inv_kpis["below_reorder_count"] == 2
    assert inv_kpis["out_of_stock_items"][0]["product_name"] == "Whole Milk 1L"
    assert inv_kpis["low_stock_items"][0]["warehouse_code"] == "WH-002"
    assert inv_kpis["low_stock_items"][1]["catalog_missing"] is True


def test_list_suppliers_tool_registered_and_missing_supplier_handled() -> None:
    """Scenario 7: sim.erp.list_suppliers exists; missing supplier returns clear error."""
    tools = {t.name: t for t in CopilotToolCatalog._simulated_read_tools()}
    assert "sim.erp.list_suppliers" in tools
    assert tools["sim.erp.list_suppliers"].classification == "read_only"

    db = MagicMock()
    db.scalar.return_value = None
    with pytest.raises(CopilotValidationError) as exc:
        CopilotToolExecutor._resolve_supplier_id(db, uuid.uuid4(), {"supplier_code": "SUP-01"})
    assert "SUP-01" in exc.value.message
    assert "was not found" in exc.value.message


def test_stock_issues_retrieve_inventory_and_suppliers_before_recommendation() -> None:
    """Scenario 8: Mixed issue+action request checks inventory and suppliers in order."""
    read_tools = {
        "sim.wms.list_inventory": _read_entry("sim.wms.list_inventory"),
        "sim.erp.list_suppliers": _read_entry("sim.erp.list_suppliers"),
    }
    catalog = MagicMock(spec=CopilotToolCatalog)
    catalog.build_catalog.return_value = (read_tools, {})
    catalog.to_llm_definitions.return_value = []
    catalog.execute_read_tool.side_effect = [
        {
            "rows": [
                {
                    "sku_code": "SKU-003",
                    "product_name": "Whole Milk 1L",
                    "warehouse_code": "WH-001",
                    "warehouse_name": "Main Store",
                    "on_hand_quantity": 0,
                    "available_quantity": 0,
                    "reorder_level": 10,
                    "stock_status": "out_of_stock",
                }
            ]
        },
        {
            "rows": [
                {
                    "supplier_code": "SUP-001",
                    "name": "FreshDairy Co.",
                    "lead_time_days": 2,
                    "is_active": True,
                }
            ]
        },
    ]

    llm = MockLLMProvider(
        structured_responses=[IntentClassification(intent="planning", in_domain=True)],
        tool_responses=[
            LLMToolResult(
                text="",
                tool_calls=[
                    LLMToolCall(name="sim.wms.list_inventory", arguments={}),
                    LLMToolCall(name="sim.erp.list_suppliers", arguments={}),
                ],
            ),
            LLMToolResult(
                text=(
                    "Whole Milk 1L is out of stock at Main Store. "
                    "FreshDairy Co. (SUP-001) is active with a 2-day lead time. "
                    "I can prepare a purchase order request for manager approval."
                )
            ),
        ],
    )
    graph = CopilotGraph(db=MagicMock(), llm_provider=llm, tool_catalog=catalog)
    state = _run_graph(
        graph, "Show me the main stock issues and help me address the most urgent one."
    )

    assert state["evidence"]["tools_used"] == [
        "sim.wms.list_inventory",
        "sim.erp.list_suppliers",
    ]
    assert state["kpis"]["inventory"]["out_of_stock_items"][0]["product_name"] == "Whole Milk 1L"
    assert state["kpis"]["suppliers"]["active_codes"] == ["SUP-001"]
    assert state["evidence"]["executed"] is False


def test_purchase_requisition_requires_manager_approval() -> None:
    """Scenario 9: Purchase requisition drafts proposal requiring manager approval."""
    write_entry = GovernedToolEntry(
        name="sim.aut_12.create_requisition",
        description="Prepare purchase requisition",
        parameters_schema={"type": "object"},
        classification="write",
        source="simulated_adapter",
    )
    catalog = MagicMock(spec=CopilotToolCatalog)
    catalog.build_catalog.return_value = ({}, {"sim.aut_12.create_requisition": write_entry})
    catalog.to_llm_definitions.return_value = []
    llm = MockLLMProvider(
        structured_responses=[
            IntentClassification(intent="action", in_domain=True),
            ActionProposalDraft(
                tool_name="sim.aut_12.create_requisition",
                arguments={"sku_code": "SKU-003", "supplier_code": "SUP-001", "quantity": 20},
                impact_summary="Order 20 units of Whole Milk 1L from FreshDairy Co.",
            ),
        ]
    )
    graph = CopilotGraph(db=MagicMock(), llm_provider=llm, tool_catalog=catalog)
    state = _run_graph(graph, "Prepare a requisition for 20 units of SKU-003 from SUP-001")

    assert state["proposal_draft"] is not None
    assert state["proposal_draft"]["requires_h_approval"] is True
    assert state["evidence"]["executed"] is False
    assert "manager approval" in state["assistant_response"].lower()


def test_tool_failure_and_partial_results_are_reported_honestly() -> None:
    """Scenario 10: One failed tool records failed_tools while preserving valid results."""
    read_tools = {
        "sim.wms.list_inventory": _read_entry("sim.wms.list_inventory"),
        "sim.erp.list_suppliers": _read_entry("sim.erp.list_suppliers"),
    }
    catalog = MagicMock(spec=CopilotToolCatalog)
    catalog.build_catalog.return_value = (read_tools, {})
    catalog.to_llm_definitions.return_value = []
    catalog.execute_read_tool.side_effect = [
        {
            "rows": [
                {
                    "sku_code": "SKU-003",
                    "product_name": "Whole Milk 1L",
                    "available_quantity": 0,
                    "on_hand_quantity": 0,
                    "stock_status": "out_of_stock",
                }
            ]
        },
        CopilotValidationError("Supplier lookup is temporarily unavailable."),
    ]
    llm = MockLLMProvider(
        structured_responses=[IntentClassification(intent="planning", in_domain=True)],
        tool_responses=[
            LLMToolResult(
                text="",
                tool_calls=[
                    LLMToolCall(name="sim.wms.list_inventory", arguments={}),
                    LLMToolCall(name="sim.erp.list_suppliers", arguments={}),
                ],
            ),
            LLMToolResult(
                text=(
                    "Whole Milk 1L is out of stock. "
                    "I could not check the supplier list right now. "
                    "Please check supplier records before ordering."
                )
            ),
        ],
    )
    graph = CopilotGraph(db=MagicMock(), llm_provider=llm, tool_catalog=catalog)
    state = _run_graph(graph, "Check stock issues and suppliers")

    assert state["evidence"]["tools_used"] == ["sim.wms.list_inventory"]
    assert state["evidence"]["failed_tools"] == ["sim.erp.list_suppliers"]
    assert state["kpis"]["inventory"]["out_of_stock_count"] == 1
    assert "could not check" in state["assistant_response"].lower()

    # Verify prompts instruct accurate multi-tool ordering & discrepancy handling
    assert "discrepancy" in _SYSTEM_READ_ANALYZE_PROMPT.lower()
    assert "suppliers" in _SYSTEM_PLAN_PROMPT.lower()
    assert "planning" in _SYSTEM_CLASSIFIER_PROMPT.lower()

"""Regression tests for QA Fix Batch 1: COPILOT-BUG-012 and UI-002."""

import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock, patch

import pytest

from app.adapters.exceptions import DomainValidationError
from app.adapters.simulated.task_desk_adapter import SimulatedTaskServiceDeskAdapter
from app.services.copilot_graph import CopilotGraph
from app.services.copilot_kpis import compute_delivery_kpis


def test_bug012_po_not_overdue_under_sim_clock_but_overdue_under_host_clock() -> None:
    """PO due Dec 17/19 is NOT overdue when sim_now=Dec 16, even if host date is Dec 22."""
    sim_now = datetime(2026, 12, 16, 8, 0, tzinfo=UTC)
    pos = [
        {
            "po_number": "PO-DEMO-001",
            "status": "in_transit",
            "expected_delivery_at": "2026-12-17T08:00:00+00:00",
        },
        {
            "po_number": "PO-DEMO-002",
            "status": "ordered",
            "expected_delivery_at": "2026-12-19T08:00:00+00:00",
        },
    ]
    kpis: dict[str, object] = {}
    CopilotGraph._accumulate_kpis(
        "sim.erp.list_purchase_orders",
        {"rows": pos, "overdue_only": False, "reference_time": sim_now.isoformat()},
        kpis,
    )
    deliveries = kpis["deliveries"]
    assert deliveries == {
        "total_purchase_orders": 2,
        "open_orders": 2,
        "overdue_orders": 0,
        "filtered_overdue_only": False,
    }


def test_bug012_overdue_under_sim_clock_and_timezone_boundary() -> None:
    """Verify overdue detection respects timezone-aware simulated clock boundary."""
    # 2026-12-17T02:00:00+05:30 == 2026-12-16T20:30:00+00:00
    sim_ist = "2026-12-17T02:00:00+05:30"
    pos = [
        {
            "po_number": "PO-EARLY",
            "status": "ordered",
            "expected_delivery_at": "2026-12-16T20:00:00+00:00",  # 30m overdue
        },
        {
            "po_number": "PO-LATER",
            "status": "in_transit",
            "expected_delivery_at": "2026-12-16T21:00:00+00:00",  # 30m future
        },
        {
            "po_number": "PO-RECEIVED",
            "status": "received",
            "expected_delivery_at": "2026-12-10T00:00:00+00:00",  # closed, never overdue
        },
    ]
    kpis: dict[str, object] = {}
    CopilotGraph._accumulate_kpis(
        "sim.erp.list_purchase_orders",
        {"rows": pos, "overdue_only": False, "reference_time": sim_ist},
        kpis,
    )
    assert kpis["deliveries"] == {
        "total_purchase_orders": 3,
        "open_orders": 2,
        "overdue_orders": 1,
        "filtered_overdue_only": False,
    }


def test_bug012_empty_and_filtered_po_results() -> None:
    """Empty filtered overdue_only result preserves open_orders=None."""
    res = compute_delivery_kpis([], overdue_only=True)
    assert res == {
        "total_purchase_orders": None,
        "open_orders": None,
        "overdue_orders": 0,
        "filtered_overdue_only": True,
    }


def test_ui002_create_ticket_rejects_invalid_priority_before_db_flush() -> None:
    """Invalid priority raises DomainValidationError instead of PostgreSQL IntegrityError."""
    db = MagicMock()
    adapter = SimulatedTaskServiceDeskAdapter(db)
    with pytest.raises(DomainValidationError, match="Invalid ticket priority"):
        adapter.create_ticket(
            store_id=uuid.uuid4(),
            ticket_ref="TKT-BAD-1",
            title="Spoiled milk",
            priority="urgent",
            assigned_queue="customer_service",
            sla_due_at=datetime.now(UTC) + timedelta(hours=4),
        )
    db.add.assert_not_called()
    db.flush.assert_not_called()


def test_ui002_create_ticket_accepts_valid_priority() -> None:
    """Valid ticket priority persists cleanly and returns serialized ticket."""
    db = MagicMock()
    db.scalar.side_effect = [None]  # no duplicate ticket_ref
    now = datetime(2026, 12, 16, 8, 0, tzinfo=UTC)
    adapter = SimulatedTaskServiceDeskAdapter(db)
    with (
        patch(
            "app.adapters.simulated.task_desk_adapter.simulated_clock_service.get_current_time",
            return_value=now,
        ),
        patch.object(adapter, "_audit"),
    ):
        res = adapter.create_ticket(
            store_id=uuid.uuid4(),
            ticket_ref="TKT-OK-1",
            title="Damaged box",
            priority="high",
            assigned_queue="customer_service",
            sla_due_at=now + timedelta(hours=24),
        )
    assert res["priority"] == "high"
    assert res["status"] == "open"
    db.add.assert_called_once()
    db.flush.assert_called_once()


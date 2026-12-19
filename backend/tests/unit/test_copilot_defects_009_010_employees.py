"""Unit tests for DEF-009 (employee names on tasks/tickets) and DEF-010 (list_employees)."""

import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import MagicMock

from app.adapters.simulated.hr_adapter import SimulatedHRAdapter
from app.adapters.simulated.task_desk_adapter import SimulatedTaskServiceDeskAdapter
from app.services.copilot_graph import _DATA_ACCURACY_POLICY
from app.services.copilot_tool_catalog import CopilotToolCatalog


def test_def009_list_tasks_includes_assigned_employee_name() -> None:
    """Tasks resolve assigned_employee_name alongside assigned_employee_id."""
    store_id = uuid.uuid4()
    emp_id = uuid.uuid4()
    now = datetime.now(UTC)

    task_assigned = SimpleNamespace(
        id=uuid.uuid4(),
        store_id=store_id,
        task_ref="TASK-001",
        title="Restock SKU-003",
        description="Move stock from backroom",
        assigned_employee_id=emp_id,
        priority="high",
        status="open",
        due_at=now,
        escalation_level=0,
        escalated_at=None,
        created_at=now,
        updated_at=now,
    )
    task_unassigned = SimpleNamespace(
        id=uuid.uuid4(),
        store_id=store_id,
        task_ref="TASK-002",
        title="Clean aisle 3",
        description="General check",
        assigned_employee_id=None,
        priority="low",
        status="open",
        due_at=now,
        escalation_level=0,
        escalated_at=None,
        created_at=now,
        updated_at=now,
    )

    db = MagicMock()
    db.scalars.return_value.all.return_value = [task_assigned, task_unassigned]
    db.execute.return_value.all.return_value = [(emp_id, "Priya Sharma")]

    rows = SimulatedTaskServiceDeskAdapter(db).list_tasks(store_id=store_id)
    assert len(rows) == 2
    assert rows[0]["assigned_employee_id"] == emp_id
    assert rows[0]["assigned_employee_name"] == "Priya Sharma"
    assert rows[1]["assigned_employee_id"] is None
    assert rows[1]["assigned_employee_name"] is None


def test_def009_list_tickets_includes_assigned_employee_name() -> None:
    """Service tickets resolve assigned_employee_name alongside assigned_employee_id."""
    store_id = uuid.uuid4()
    emp_id = uuid.uuid4()
    now = datetime.now(UTC)

    ticket = SimpleNamespace(
        id=uuid.uuid4(),
        store_id=store_id,
        ticket_ref="TKT-001",
        complaint_id=None,
        title="Damaged packaging on aisle 3",
        priority="high",
        status="open",
        assigned_queue="floor_ops",
        assigned_employee_id=emp_id,
        sla_due_at=now,
        created_at=now,
        updated_at=now,
    )

    db = MagicMock()
    db.scalars.return_value.all.return_value = [ticket]
    db.execute.return_value.all.return_value = [(emp_id, "Rahul Verma")]

    rows = SimulatedTaskServiceDeskAdapter(db).list_tickets(store_id=store_id)
    assert len(rows) == 1
    assert rows[0]["assigned_employee_name"] == "Rahul Verma"


def test_def010_hr_list_employees_returns_directory_fields() -> None:
    """SimulatedHRAdapter.list_employees returns non-sensitive staff directory fields."""
    store_id = uuid.uuid4()
    emp = SimpleNamespace(
        id=uuid.uuid4(),
        employee_code="EMP-001",
        full_name="Asha Patel",
        job_role="Cashier",
        is_active=True,
    )
    db = MagicMock()
    db.scalars.return_value.all.return_value = [emp]

    rows = SimulatedHRAdapter(db).list_employees(store_id=store_id, active_only=True)
    assert rows == [
        {
            "id": emp.id,
            "employee_code": "EMP-001",
            "full_name": "Asha Patel",
            "job_role": "Cashier",
            "is_active": True,
        }
    ]


def test_def010_copilot_tool_catalog_exposes_list_employees_read_only() -> None:
    """CopilotToolCatalog registers sim.hr.list_employees as read_only."""
    entries = CopilotToolCatalog._simulated_read_tools()
    emp_entry = next((e for e in entries if e.name == "sim.hr.list_employees"), None)
    assert emp_entry is not None
    assert emp_entry.classification == "read_only"
    assert emp_entry.source == "simulated_adapter"
    assert "sim.hr.list_employees" in _DATA_ACCURACY_POLICY
    assert "assigned_employee_name" in _DATA_ACCURACY_POLICY

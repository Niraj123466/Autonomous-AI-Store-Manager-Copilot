"""Unit tests for deterministic simulated-system business rules and invariants."""

from decimal import Decimal

import pytest

from app.adapters.exceptions import (
    DomainInvariantError,
    DomainNotFoundError,
    DomainValidationError,
    InvalidStateTransitionError,
)
from app.adapters.simulated.erp_adapter import _PO_TRANSITIONS, _REQ_TRANSITIONS
from app.adapters.simulated.hr_adapter import _SHIFT_TRANSITIONS
from app.adapters.simulated.task_desk_adapter import _TASK_TRANSITIONS, _TICKET_TRANSITIONS


def test_exception_status_codes() -> None:
    assert DomainValidationError("bad").status_code == 422
    assert DomainNotFoundError("missing").status_code == 404
    assert DomainInvariantError("invariant").status_code == 409
    assert InvalidStateTransitionError("transition").status_code == 409


def test_erp_state_machines_are_closed_on_terminal_states() -> None:
    assert _REQ_TRANSITIONS["rejected"] == set()
    assert _REQ_TRANSITIONS["converted"] == set()
    assert _REQ_TRANSITIONS["cancelled"] == set()
    assert "approved" in _REQ_TRANSITIONS["pending"]

    assert _PO_TRANSITIONS["received"] == set()
    assert _PO_TRANSITIONS["cancelled"] == set()
    assert "received" in _PO_TRANSITIONS["in_transit"]


def test_hr_and_desk_state_machines() -> None:
    assert _SHIFT_TRANSITIONS["scheduled"] == {"completed", "absent", "cancelled"}
    assert _SHIFT_TRANSITIONS["absent"] == set()

    assert _TASK_TRANSITIONS["completed"] == set()
    assert "in_progress" in _TASK_TRANSITIONS["open"]

    assert _TICKET_TRANSITIONS["closed"] == set()
    assert "escalated" in _TICKET_TRANSITIONS["open"]


@pytest.mark.parametrize(
    ("net", "target", "expected_variance", "expected_shortfall_pct"),
    [
        (Decimal("400.00"), Decimal("500.00"), Decimal("-100.00"), Decimal("20.00")),
        (Decimal("600.00"), Decimal("500.00"), Decimal("100.00"), Decimal("0.00")),
        (Decimal("0.00"), Decimal("0.00"), Decimal("0.00"), Decimal("0.00")),
    ],
)
def test_deterministic_sales_target_variance_formula(
    net: Decimal,
    target: Decimal,
    expected_variance: Decimal,
    expected_shortfall_pct: Decimal,
) -> None:
    variance = net - target
    shortfall_pct = (
        (((target - net) / target) * Decimal("100")).quantize(Decimal("0.01"))
        if target > Decimal("0.00") and net < target
        else Decimal("0.00")
    )
    assert variance == expected_variance
    assert shortfall_pct == expected_shortfall_pct


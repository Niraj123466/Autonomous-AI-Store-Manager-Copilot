"""Unit tests for Feature 006 foundational schemas, policies, and exceptions (T001-T008)."""

import pytest
from pydantic import ValidationError

from app.adapters.exceptions import (
    AutonomousExecutionConflictError,
    AutonomousExecutionForbiddenError,
    AutonomousExecutionNotFoundError,
    AutonomousExecutionValidationError,
    InvalidAutonomousPolicyError,
)
from app.core.config import Settings
from app.schemas.autonomous_execution import (
    ComplaintsPolicy,
    OverdueTasksPolicy,
    PurchasingPolicy,
    ReplenishmentPolicy,
    TransferPolicy,
    WorkerPolicy,
)
from app.services.autonomous_policy_service import AutonomousPolicyService


def test_autonomous_settings_and_exceptions() -> None:
    cfg = Settings()
    assert cfg.execution_worker_lease_seconds == 120
    assert cfg.execution_worker_max_retries == 3
    assert cfg.execution_worker_backoff_base_seconds == 15

    assert AutonomousExecutionNotFoundError().status_code == 404
    assert AutonomousExecutionForbiddenError().status_code == 403
    assert AutonomousExecutionValidationError("bad").status_code == 422
    assert AutonomousExecutionConflictError("conflict").status_code == 409
    assert InvalidAutonomousPolicyError("bad policy").status_code == 422


def test_autonomous_policy_bounds_and_cross_field_validation() -> None:
    assert ReplenishmentPolicy().shelf_min_qty < ReplenishmentPolicy().shelf_target_qty
    with pytest.raises(ValidationError):
        ReplenishmentPolicy(shelf_min_qty=20, shelf_target_qty=20)

    assert TransferPolicy().dest_min_qty < TransferPolicy().dest_target_qty
    with pytest.raises(ValidationError):
        TransferPolicy(dest_min_qty=30, dest_target_qty=25)

    with pytest.raises(ValidationError):
        PurchasingPolicy(target_multiplier=0)

    with pytest.raises(ValidationError):
        ComplaintsPolicy(sla_hours={"critical": 0, "high": 12, "medium": 24, "low": 48})

    assert OverdueTasksPolicy().escalate_after_minutes > OverdueTasksPolicy().reminder_after_minutes
    with pytest.raises(ValidationError):
        OverdueTasksPolicy(reminder_after_minutes=120, escalate_after_minutes=60)

    with pytest.raises(ValidationError):
        WorkerPolicy(lease_seconds=5)


def test_policy_service_rejects_corrupted_values_without_silent_fallback() -> None:
    with pytest.raises(InvalidAutonomousPolicyError):
        AutonomousPolicyService._validate_record(
            "autonomous.replenishment",
            {"shelf_min_qty": 50, "shelf_target_qty": 10},
        )


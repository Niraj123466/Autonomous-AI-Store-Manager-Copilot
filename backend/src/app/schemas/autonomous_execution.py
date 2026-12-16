"""Pydantic v2 schemas for Feature 006 — Autonomous Execution."""

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

AutonomousActivityCode = Literal["AUT-11", "AUT-12", "AUT-13", "AUT-22", "AUT-30"]
AutonomousClassification = Literal["A", "H"]
AutonomousPolicyKey = Literal[
    "autonomous.replenishment",
    "autonomous.transfer",
    "autonomous.purchasing",
    "autonomous.complaints",
    "autonomous.overdue_tasks",
    "autonomous.worker",
]


# ---------------------------------------------------------------------------
# Configurable Policy Schemas (ADR-036)
# ---------------------------------------------------------------------------


class ReplenishmentPolicy(BaseModel):
    """Policy for AUT-11 (Low shelf stock replenishment)."""

    model_config = ConfigDict(extra="forbid")

    shelf_min_qty: int = Field(default=5, ge=0, le=10000)
    shelf_target_qty: int = Field(default=20, ge=1, le=10000)
    backroom_min_reserve: int = Field(default=0, ge=0, le=10000)
    cooldown_minutes: int = Field(default=60, ge=1, le=10080)
    task_due_hours: int = Field(default=2, ge=1, le=168)

    @model_validator(mode="after")
    def _check_shelf_bounds(self) -> "ReplenishmentPolicy":
        if self.shelf_min_qty >= self.shelf_target_qty:
            raise ValueError("shelf_min_qty must be strictly less than shelf_target_qty.")
        return self


class TransferPolicy(BaseModel):
    """Policy for AUT-13 (Inter-warehouse surplus transfer)."""

    model_config = ConfigDict(extra="forbid")

    dest_min_qty: int = Field(default=10, ge=0, le=10000)
    dest_target_qty: int = Field(default=25, ge=1, le=10000)
    src_safety_buffer: int = Field(default=15, ge=0, le=10000)
    min_transfer_qty: int = Field(default=5, ge=1, le=10000)
    cooldown_minutes: int = Field(default=120, ge=1, le=10080)

    @model_validator(mode="after")
    def _check_dest_bounds(self) -> "TransferPolicy":
        if self.dest_min_qty >= self.dest_target_qty:
            raise ValueError("dest_min_qty must be strictly less than dest_target_qty.")
        return self


class PurchasingPolicy(BaseModel):
    """Policy for AUT-12 (External purchase requisition)."""

    model_config = ConfigDict(extra="forbid")

    target_multiplier: int = Field(default=2, ge=1, le=10)
    min_order_qty: int = Field(default=10, ge=1, le=10000)
    cooldown_minutes: int = Field(default=240, ge=1, le=10080)


def _default_severity_priority() -> dict[str, Literal["low", "medium", "high", "critical"]]:
    return {
        "critical": "critical",
        "high": "high",
        "medium": "medium",
        "low": "low",
    }


class ComplaintsPolicy(BaseModel):
    """Policy for AUT-22 (Customer complaint service ticket)."""

    model_config = ConfigDict(extra="forbid")

    severity_priority: dict[str, Literal["low", "medium", "high", "critical"]] = Field(
        default_factory=_default_severity_priority
    )
    default_queue: str = Field(default="customer_service", min_length=1, max_length=64)
    sla_hours: dict[str, int] = Field(
        default_factory=lambda: {
            "critical": 4,
            "high": 12,
            "medium": 24,
            "low": 48,
        }
    )

    @model_validator(mode="after")
    def _check_sla_hours(self) -> "ComplaintsPolicy":
        required_levels = {"low", "medium", "high", "critical"}
        if not required_levels.issubset(self.severity_priority.keys()):
            raise ValueError("severity_priority must map low, medium, high, and critical.")
        if not required_levels.issubset(self.sla_hours.keys()):
            raise ValueError("sla_hours must define hours for low, medium, high, and critical.")
        for level, hours in self.sla_hours.items():
            if not (1 <= hours <= 720):
                raise ValueError(f"sla_hours[{level!r}] must be between 1 and 720 hours.")
        return self


class OverdueTasksPolicy(BaseModel):
    """Policy for AUT-30 (Overdue task reminder and SLA escalation)."""

    model_config = ConfigDict(extra="forbid")

    reminder_after_minutes: int = Field(default=30, ge=1, le=10080)
    reminder_cooldown_minutes: int = Field(default=60, ge=1, le=10080)
    escalate_after_minutes: int = Field(default=120, ge=2, le=43200)
    escalation_cooldown_minutes: int = Field(default=120, ge=1, le=10080)
    max_escalation_level: int = Field(default=3, ge=1, le=10)

    @model_validator(mode="after")
    def _check_sla_order(self) -> "OverdueTasksPolicy":
        if self.escalate_after_minutes <= self.reminder_after_minutes:
            raise ValueError("escalate_after_minutes must be greater than reminder_after_minutes.")
        return self


class WorkerPolicy(BaseModel):
    """Policy for ADR-031 worker leases and bounded retries."""

    model_config = ConfigDict(extra="forbid")

    lease_seconds: int = Field(default=120, ge=10, le=3600)
    max_retries: int = Field(default=3, ge=0, le=10)
    backoff_base_seconds: int = Field(default=15, ge=1, le=600)


# ---------------------------------------------------------------------------
# API Request & Response Contracts
# ---------------------------------------------------------------------------


class ExecutionScanRequest(BaseModel):
    """Optional parameters for triggering an on-demand execution scan."""

    model_config = ConfigDict(extra="forbid")

    activities: list[str] | None = None
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=128)
    process_inline: bool = False


class ScheduledExecutionRequest(BaseModel):
    """Payload for authenticated internal scheduled scan trigger."""

    model_config = ConfigDict(extra="forbid")

    organization_id: uuid.UUID
    store_id: uuid.UUID
    idempotency_key: str = Field(min_length=1, max_length=128)
    activities: list[str] | None = None


class ExecutionStateChangeRequest(BaseModel):
    """Request body for pausing or resuming store autonomous execution."""

    model_config = ConfigDict(extra="forbid")

    reason: str | None = Field(default=None, max_length=500)


class JobReconcileRequest(BaseModel):
    """Operator reconciliation payload for a job in reconciliation_required."""

    model_config = ConfigDict(extra="forbid")

    resolution: Literal["confirm_completed", "mark_failed"]
    operator_note: str = Field(min_length=3, max_length=1000)
    source_reference_id: str | None = Field(default=None, max_length=128)


class AutonomousExecutionJobOut(BaseModel):
    """Serialized AutonomousExecutionJob contract."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    store_id: uuid.UUID
    activity_code: str
    classification: str
    trigger_type: str
    source_ref_type: str
    source_ref_id: str
    shortage_scope_key: str | None
    idempotency_key: str
    status: str
    lifecycle_stage: str
    attempt_count: int
    max_retries: int
    next_retry_at: datetime | None
    lease_owner: str | None
    lease_expires_at: datetime | None
    h_approval_request_id: uuid.UUID | None
    linked_task_id: uuid.UUID | None
    linked_ticket_id: uuid.UUID | None
    payload_json: dict[str, Any]
    verification_evidence_json: dict[str, Any] | None
    error_code: str | None
    error_summary: str | None
    triggered_at_sim_time: datetime
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class ExecutionScanResponse(BaseModel):
    """Response for on-demand and scheduled autonomous execution scans."""

    store_id: uuid.UUID
    status: Literal["completed", "partial_failure", "skipped_paused"]
    jobs_enqueued: int
    jobs_deduplicated: int
    jobs_processed: int
    jobs: list[AutonomousExecutionJobOut]


class AutonomousExecutionStateOut(BaseModel):
    """Store autonomous execution pause/resume state and queue summary."""

    model_config = ConfigDict(from_attributes=True)

    store_id: uuid.UUID
    organization_id: uuid.UUID
    status: Literal["active", "paused"]
    reason: str | None
    paused_by_user_id: uuid.UUID | None
    paused_at: datetime | None
    resumed_by_user_id: uuid.UUID | None
    resumed_at: datetime | None
    updated_at: datetime
    queue_counts: dict[str, int] = Field(default_factory=dict)


class AutonomousPolicyEntryOut(BaseModel):
    """Effective autonomous policy value and resolution source."""

    policy_key: str
    source: Literal["store", "organization", "default"]
    value: dict[str, Any]


class SimulatedNotificationOut(BaseModel):
    """Serialized SimulatedNotification contract."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    store_id: uuid.UUID
    task_id: uuid.UUID
    recipient_type: Literal["employee", "manager"]
    recipient_employee_id: uuid.UUID | None
    recipient_user_id: uuid.UUID | None
    notification_type: Literal["reminder", "escalation"]
    escalation_level: int
    idempotency_key: str
    message: str
    sent_at_sim_time: datetime
    created_at: datetime

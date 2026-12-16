"""Pydantic v2 schemas for Proactive Monitoring (Feature 005)."""

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

MonitoringActivityId = Literal["MON-01", "MON-05", "MON-07", "MON-09"]
SeverityLevel = Literal["critical", "high", "medium", "low"]
FindingStatus = Literal["open", "acknowledged", "resolved", "dismissed"]
MonitoringStateStatus = Literal["active", "paused"]
MonitoringTriggerType = Literal["manual", "event_replay", "scheduled"]
MonitoringRunStatus = Literal[
    "running",
    "completed",
    "partial_failure",
    "blocked",
    "failed",
    "skipped_paused",
]
MonitoringPolicyKey = Literal[
    "monitoring.sales_shortfall",
    "monitoring.stock_levels",
    "monitoring.supply_risk",
    "monitoring.shift_coverage",
    "monitoring.prioritization",
]


# ---------------------------------------------------------------------------
# Policy Schemas (data-model.md#3)
# ---------------------------------------------------------------------------


class SalesShortfallPolicy(BaseModel):
    """Configurable policy for MON-01 daily sales vs. target."""

    model_config = ConfigDict(extra="forbid")

    mode: Literal["full_day", "prorated_intraday"] = "full_day"
    shortfall_threshold_pct: float = Field(default=10.0, gt=0.0, le=100.0)
    high_severity_pct: float = Field(default=20.0, gt=0.0, le=100.0)
    critical_severity_pct: float = Field(default=30.0, gt=0.0, le=100.0)
    operating_start_hour: int = Field(default=8, ge=0, le=23)
    operating_end_hour: int = Field(default=22, ge=1, le=24)
    min_elapsed_hours: float = Field(default=2.0, ge=0.25, le=24.0)

    @model_validator(mode="after")
    def _validate_cross_fields(self) -> "SalesShortfallPolicy":
        if not (
            self.shortfall_threshold_pct
            <= self.high_severity_pct
            <= self.critical_severity_pct
        ):
            raise ValueError(
                "shortfall_threshold_pct <= high_severity_pct <= critical_severity_pct required"
            )
        if not (self.operating_start_hour < self.operating_end_hour):
            raise ValueError("operating_start_hour must be less than operating_end_hour")
        span = float(self.operating_end_hour - self.operating_start_hour)
        if self.min_elapsed_hours > span:
            raise ValueError("min_elapsed_hours cannot exceed operating hour span")
        return self


class StockLevelsPolicy(BaseModel):
    """Configurable policy for MON-05 out-of-stock / below-reorder checks."""

    model_config = ConfigDict(extra="forbid")

    out_of_stock_severity: SeverityLevel = "critical"
    below_reorder_severity: SeverityLevel = "high"
    shelf_low_severity: SeverityLevel = "medium"
    include_warehouse_breakdown: bool = True


class SupplyRiskPolicy(BaseModel):
    """Configurable policy for MON-07 overdue deliveries & incoming supply risk."""

    model_config = ConfigDict(extra="forbid")

    risk_lookahead_hours: int = Field(default=48, ge=1, le=720)
    overdue_high_hours: int = Field(default=24, ge=1, le=720)
    overdue_critical_hours: int = Field(default=48, ge=1, le=720)

    @model_validator(mode="after")
    def _validate_cross_fields(self) -> "SupplyRiskPolicy":
        if self.overdue_high_hours > self.overdue_critical_hours:
            raise ValueError("overdue_high_hours must be <= overdue_critical_hours")
        return self


class ShiftCoveragePolicy(BaseModel):
    """Configurable policy for MON-09 upcoming shift coverage checks."""

    model_config = ConfigDict(extra="forbid")

    lookahead_days: int = Field(default=3, ge=1, le=30)
    critical_deficit_ratio: float = Field(default=0.5, gt=0.0, le=1.0)


class PrioritizationPolicy(BaseModel):
    """Configurable policy for MON-10 urgency & impact ranking."""

    model_config = ConfigDict(extra="forbid")

    severity_weights: dict[str, float] = Field(
        default_factory=lambda: {
            "critical": 100.0,
            "high": 75.0,
            "medium": 50.0,
            "low": 25.0,
        }
    )
    urgency_weight: float = Field(default=0.6, ge=0.0, le=1.0)
    impact_weight: float = Field(default=0.4, ge=0.0, le=1.0)
    overdue_task_base_urgency: float = Field(default=70.0, ge=0.0, le=100.0)
    overdue_hour_boost: float = Field(default=1.5, ge=0.0, le=20.0)
    max_urgency_score: float = Field(default=100.0, ge=1.0, le=100.0)

    @model_validator(mode="after")
    def _validate_cross_fields(self) -> "PrioritizationPolicy":
        required_keys = {"critical", "high", "medium", "low"}
        if set(self.severity_weights.keys()) != required_keys:
            raise ValueError(f"severity_weights must contain exact keys {sorted(required_keys)}")
        for k, v in self.severity_weights.items():
            if not (0.0 <= float(v) <= 100.0):
                raise ValueError(f"severity_weights[{k}] must be in [0.0, 100.0]")
        if abs((self.urgency_weight + self.impact_weight) - 1.0) > 1e-6:
            raise ValueError("urgency_weight + impact_weight must equal 1.0")
        return self


# ---------------------------------------------------------------------------
# API Request / Response Schemas
# ---------------------------------------------------------------------------


class MonitoringRunTriggerRequest(BaseModel):
    """On-demand monitoring run trigger payload."""

    activities: list[str] | None = None
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=128)


class ScheduledRunRequest(BaseModel):
    """External CronJob / K8s CronJob scheduled trigger payload."""

    organization_id: uuid.UUID
    store_id: uuid.UUID
    idempotency_key: str = Field(min_length=1, max_length=128)
    activities: list[str] | None = None


class MonitoringRunOut(BaseModel):
    """Serialized monitoring run summary."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    store_id: uuid.UUID
    trigger_type: MonitoringTriggerType
    idempotency_key: str | None
    triggered_by_user_id: uuid.UUID | None
    evaluated_at_sim_time: datetime
    status: MonitoringRunStatus
    activity_results_json: dict[str, Any]
    findings_created: int
    findings_updated: int
    findings_resolved: int
    error_summary: str | None
    started_at: datetime
    completed_at: datetime | None


class MonitoringStateChangeRequest(BaseModel):
    """Pause or resume monitoring request."""

    reason: str | None = Field(default=None, max_length=500)


class MonitoringStateOut(BaseModel):
    """Per-store monitoring operational state."""

    model_config = ConfigDict(from_attributes=True)

    store_id: uuid.UUID
    organization_id: uuid.UUID
    status: MonitoringStateStatus
    reason: str | None
    paused_by_user_id: uuid.UUID | None
    paused_at: datetime | None
    resumed_by_user_id: uuid.UUID | None
    resumed_at: datetime | None
    updated_at: datetime


class MonitoringStateWithLatestRunOut(BaseModel):
    """Combined monitoring state and latest run summary."""

    state: MonitoringStateOut
    latest_run: MonitoringRunOut | None = None


class FindingActionRequest(BaseModel):
    """Acknowledge, dismiss, or resolve finding request."""

    note: str | None = Field(default=None, max_length=1000)


class MonitoringFindingOut(BaseModel):
    """Serialized monitoring finding."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    store_id: uuid.UUID
    activity_id: MonitoringActivityId
    dedup_key: str
    target_entity_type: str
    target_entity_id: str
    severity: SeverityLevel
    status: FindingStatus
    title: str
    business_impact: str
    evidence_json: dict[str, Any]
    recommended_actions_json: list[dict[str, Any]]
    first_detected_run_id: uuid.UUID
    last_observed_run_id: uuid.UUID
    first_detected_at: datetime
    last_observed_at: datetime
    acknowledged_by_user_id: uuid.UUID | None
    acknowledged_at: datetime | None
    acknowledgement_note: str | None
    resolved_run_id: uuid.UUID | None
    resolved_at: datetime | None
    resolution_evidence_json: dict[str, Any] | None
    dismissed_by_user_id: uuid.UUID | None
    dismissed_at: datetime | None
    dismissal_note: str | None


class PrioritizedIssueOut(BaseModel):
    """Single item in the MON-10 prioritized issue queue."""

    rank: int
    source_type: Literal["monitoring_finding", "operational_task", "service_ticket"]
    source_id: str
    activity_id: str | None = None
    title: str
    severity_or_priority: str
    status: str
    urgency_score: float
    impact_score: float
    composite_priority_score: float
    due_or_detected_at: datetime
    details: dict[str, Any] = Field(default_factory=dict)


class PrioritizedIssuesResponse(BaseModel):
    """Response for MON-10 prioritized ranking."""

    store_id: uuid.UUID
    evaluated_at_sim_time: datetime
    total_items: int
    items: list[PrioritizedIssueOut]


class MonitoringPolicyEntryOut(BaseModel):
    """Resolved monitoring policy entry with precedence source."""

    policy_key: MonitoringPolicyKey
    source: Literal["store", "organization", "default"]
    value: dict[str, Any]


class MonitoringPolicyUpdateRequest(BaseModel):
    """Admin policy update payload."""

    value: dict[str, Any]


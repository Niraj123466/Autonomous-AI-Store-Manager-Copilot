"""Pydantic v2 schemas for the Deterministic Policy Engine (Phase 2 Milestone B.3)."""

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

PolicyOutcome = Literal["ALLOW", "DENY", "REQUIRE_APPROVAL", "ALLOW_WITH_CONSTRAINTS"]
PolicyChannel = Literal["copilot", "autonomous_worker", "api"]
ScopeMode = Literal["store", "org_wide"]
ValuationBasis = Literal[
    "selling_price",
    "purchase_cost",
    "supplier_quotation",
    "external_authoritative",
    "unresolved",
]


class FinancialResolution(BaseModel):
    """Authoritative pre-resolved monetary valuation from PostgreSQL (zero LLM trust)."""

    model_config = ConfigDict(frozen=True)

    valuation_basis: ValuationBasis = "unresolved"
    resolved_amount: float | None = None
    currency: str = "USD"
    authoritative_source: str | None = None
    resolved_at: datetime
    calculation_inputs: dict[str, Any] = Field(default_factory=dict)


class PolicyActorContext(BaseModel):
    """Trusted server-side actor identity and role."""

    model_config = ConfigDict(frozen=True)

    user_id: uuid.UUID | None = None
    role: str
    permissions: tuple[str, ...] = ()


class PolicyScopeContext(BaseModel):
    """Trusted server-side organization and store scope."""

    model_config = ConfigDict(frozen=True)

    organization_id: uuid.UUID
    store_id: uuid.UUID | None = None
    scope_mode: ScopeMode = "store"


class PolicyCapabilitySnapshot(BaseModel):
    """Immutable snapshot of the target capability definition & published version."""

    model_config = ConfigDict(frozen=True)

    capability_definition_id: uuid.UUID
    capability_version_id: uuid.UUID | None = None
    capability_key: str
    capability_source: str
    department: str
    lifecycle_status: str
    is_enabled: bool
    version_status: str | None = None
    spec_hash: str
    rw_classification: str
    side_effect_class: str
    risk_level: str
    autonomy_eligibility: str
    scope_support: str
    idempotency_mode: str
    verification_mode: str
    required_permissions: dict[str, Any] = Field(default_factory=dict)


class PolicyHealthSnapshot(BaseModel):
    """Pre-resolved capability health and circuit-breaker state."""

    model_config = ConfigDict(frozen=True)

    health_status: str = "healthy"
    consecutive_failures: int = 0
    circuit_open_until: datetime | None = None


class PolicyMCPContextSnapshot(BaseModel):
    """Pre-resolved MCP server tenant context configuration."""

    model_config = ConfigDict(frozen=True)

    mcp_server_id: uuid.UUID | None = None
    tenant_context_mode: str | None = None


class PolicyEnvironmentSnapshot(BaseModel):
    """Pre-resolved simulated clock, timezone, and operational pause fences."""

    model_config = ConfigDict(frozen=True)

    evaluated_at_utc: datetime
    simulated_store_time: datetime
    store_timezone: str = "UTC"
    is_monitoring_paused: bool = False
    is_autonomous_paused: bool = False


class PolicyRuleConfig(BaseModel):
    """Validated structure for policy_definitions.rules_json (fail-closed on invalid schema)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    effect: PolicyOutcome | None = None
    max_auto_approve_amount: float | None = Field(default=None, ge=0.0)
    hard_max_amount: float | None = Field(default=None, ge=0.0)
    max_quantity: int | None = Field(default=None, ge=0)
    hard_max_quantity: int | None = Field(default=None, ge=0)
    allowed_hours_window: tuple[int, int] | None = None
    allow_store_relaxation: bool = False
    relaxation_bounds: dict[str, tuple[float, float]] = Field(default_factory=dict)
    requires_h_approval: bool | None = None
    allowed_roles: tuple[str, ...] | None = None
    constraints: dict[str, Any] = Field(default_factory=dict)
    justification: str | None = None

    @field_validator("allowed_hours_window")
    @classmethod
    def _validate_hours_window(cls, v: tuple[int, int] | None) -> tuple[int, int] | None:
        if v is not None:
            start_h, end_h = v
            if not (0 <= start_h <= 23 and 0 <= end_h <= 23):
                raise ValueError("allowed_hours_window hours must be between 0 and 23.")
        return v


class PolicyRuleSnapshot(BaseModel):
    """Snapshot of a published policy_definitions row."""

    model_config = ConfigDict(frozen=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    store_id: uuid.UUID | None = None
    policy_key: str
    version_number: int
    priority: int
    spec_hash: str
    rules_json: dict[str, Any]


class PolicyEvaluationRequest(BaseModel):
    """Immutable, fully pre-resolved input to pure PolicyEngine.evaluate()."""

    model_config = ConfigDict(frozen=True)

    actor: PolicyActorContext
    scope: PolicyScopeContext
    channel: PolicyChannel
    capability: PolicyCapabilitySnapshot
    health_snapshot: PolicyHealthSnapshot = Field(default_factory=PolicyHealthSnapshot)
    mcp_context_snapshot: PolicyMCPContextSnapshot = Field(
        default_factory=PolicyMCPContextSnapshot
    )
    environment_snapshot: PolicyEnvironmentSnapshot
    financial_resolution: FinancialResolution
    validated_arguments: dict[str, Any] = Field(default_factory=dict)
    canonical_arguments_hash: str
    resolved_policies: tuple[PolicyRuleSnapshot, ...] = ()


class PolicyDecision(BaseModel):
    """Deterministic output of PolicyEngine.evaluate()."""

    model_config = ConfigDict(frozen=True)

    outcome: PolicyOutcome
    reason_code: str
    explanation: str
    matched_policy_ids: tuple[uuid.UUID, ...] = ()
    constraints: dict[str, Any] = Field(default_factory=dict)
    requires_h_approval: bool = False
    financial_evidence: dict[str, Any] = Field(default_factory=dict)
    capability_spec_hash: str
    store_relaxation_applied: bool = False
    relaxation_audit_details: dict[str, Any] | None = None


class PolicyEvaluationLogRead(BaseModel):
    """Serialized append-only policy evaluation log record."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    store_id: uuid.UUID | None
    capability_version_id: uuid.UUID | None
    capability_key: str
    actor_user_id: uuid.UUID | None
    actor_role: str
    channel: str
    outcome: str
    reason_code: str
    canonical_arguments_hash: str
    financial_evidence_json: dict[str, Any]
    matched_policy_ids_json: list[Any]
    constraints_json: dict[str, Any]
    evaluated_at: datetime


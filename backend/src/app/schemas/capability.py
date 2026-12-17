"""Pydantic v2 Universal Capability Contract and Registry schemas (Phase 2 Milestone B.1)."""

import hashlib
import json
import re
import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.services.mcp_schema_validator import _validate_json_schema

CANONICAL_DEPARTMENTS = (
    "sales_revenue",
    "inventory",
    "warehouse_supply_chain",
    "procurement_suppliers",
    "employee_hr",
    "expiry_waste",
    "pricing_promotions",
    "finance_profitability",
    "store_operations",
    "risk_anomaly",
    "reporting_bi",
    "custom",
)

DepartmentSlug = Literal[
    "sales_revenue",
    "inventory",
    "warehouse_supply_chain",
    "procurement_suppliers",
    "employee_hr",
    "expiry_waste",
    "pricing_promotions",
    "finance_profitability",
    "store_operations",
    "risk_anomaly",
    "reporting_bi",
    "custom",
]

CapabilitySource = Literal["internal", "mcp", "analytics", "platform"]
LifecycleStatus = Literal[
    "registered",
    "validated",
    "authorized",
    "enabled",
    "disabled",
    "deprecated",
    "retired",
]
VersionStatus = Literal["draft", "published"]
RWClassification = Literal["read_only", "write"]
SideEffectClass = Literal[
    "none",
    "internal_reversible",
    "internal_irreversible",
    "external_mcp",
    "notification",
    "financial_commitment",
]
RiskLevel = Literal["low", "medium", "high", "critical"]
AutonomyEligibility = Literal[
    "auto_eligible",
    "confirm_only",
    "h_approval_required",
    "manual_only",
]
ScopeSupport = Literal["store_required", "org_or_store", "org_only"]
IdempotencyMode = Literal["native_idempotent", "required_key", "non_idempotent"]
VerificationMode = Literal[
    "none",
    "db_read_back",
    "mcp_verification_hook",
    "operator_reconciliation",
]
HealthStatus = Literal["healthy", "degraded", "unavailable", "circuit_open"]
CreationSource = Literal["system_seed", "mcp_discovery", "api", "config"]

_CAPABILITY_KEY_RE = re.compile(
    r"^(internal|mcp|analytics|platform)\.[a-z0-9][a-z0-9_-]*\.[a-zA-Z0-9_.:-]+$"
)
_SERVER_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,62}[a-z0-9]?$")


def compute_canonical_json(payload: Any) -> str:
    """Serialize any JSON-compatible value deterministically."""
    return json.dumps(payload, sort_keys=True, separators=(",", ":"))


def compute_sha256_hex(payload: Any) -> str:
    """Compute SHA-256 hex digest of canonical JSON representation."""
    return hashlib.sha256(compute_canonical_json(payload).encode("utf-8")).hexdigest()


def compute_schema_hash(
    input_schema_json: dict[str, Any],
    output_schema_json: dict[str, Any] | None = None,
) -> str:
    """Compute deterministic SHA-256 hash of input and output schemas."""
    return compute_sha256_hex(
        {"input_schema": input_schema_json, "output_schema": output_schema_json}
    )


def compute_canonical_arguments_hash(arguments: dict[str, Any]) -> str:
    """Compute deterministic SHA-256 hash of canonicalized execution arguments."""
    return compute_sha256_hex(arguments)


def build_mcp_capability_key(server_slug: str, tool_name: str) -> str:
    """Build collision-free canonical MCP capability key: mcp.<server_slug>.<tool_name>."""
    slug = server_slug.strip().lower()
    if not _SERVER_SLUG_RE.match(slug):
        raise ValueError(f"Invalid MCP server_slug: {server_slug!r}")
    tool = tool_name.strip()
    if not tool or len(tool) > 128:
        raise ValueError(f"Invalid MCP tool_name: {tool_name!r}")
    key = f"mcp.{slug}.{tool}"
    if len(key) > 160:
        raise ValueError("Canonical MCP capability_key exceeds 160 characters.")
    return key


def _default_capability_roles() -> list[Literal["Administrator", "Manager", "system_worker"]]:
    return ["Administrator"]


class RequiredPermissionsContract(BaseModel):
    """Dimension 8: RBAC roles and fine-grained permission scopes."""

    roles: list[Literal["Administrator", "Manager", "system_worker"]] = Field(
        default_factory=_default_capability_roles
    )
    scopes: list[str] = Field(default_factory=list)


class TimeoutRetryPolicyContract(BaseModel):
    """Dimension 13: Timeout and retry bounds."""

    timeout_seconds: float = Field(default=15.0, gt=0.0, le=60.0)
    connect_timeout_seconds: float = Field(default=5.0, gt=0.0, le=30.0)
    max_retries: int = Field(default=0, ge=0, le=3)
    retry_on_read_only_only: bool = True


class DependenciesContract(BaseModel):
    """Dimension 15: Required integrations and table/pool dependencies."""

    mcp_server_id: uuid.UUID | None = None
    adapter_key: str | None = None
    requires_analytics_pool: bool = False
    required_tables: list[str] = Field(default_factory=list)


class ApprovalRequirementsContract(BaseModel):
    """Dimension 17: Default approval requirements."""

    default_class: Literal["none", "A", "H"] = "none"
    require_initiator_confirm: bool = True
    h_approval_ttl_minutes: int | None = Field(default=None, ge=1, le=10080)


class AuditMetadataContract(BaseModel):
    """Dimension 19: Audit visibility and redaction rules."""

    visibility_scope: Literal["store_policy_permitted", "admin_only"] = "store_policy_permitted"
    redact_fields: list[str] = Field(default_factory=list)
    audit_input_args: bool = True
    audit_output_summary: bool = True


class UniversalCapabilityContract(BaseModel):
    """19-dimension Universal Capability Contract for all 4 capability sources."""

    # 1. Identity
    capability_key: str = Field(min_length=5, max_length=160)
    # 2. Name & Description
    name: str = Field(min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=4000)
    # 3. Department & Category
    department: DepartmentSlug
    category: str = Field(min_length=1, max_length=64)
    # 4. Source
    capability_source: CapabilitySource
    # 5. Version
    version_number: int = Field(default=1, ge=1)
    version_status: VersionStatus = "draft"
    # 5b. Lifecycle & Readiness
    lifecycle_status: LifecycleStatus = "registered"
    is_enabled: bool = False
    # 6 & 7. Input / Output Schemas
    input_schema_json: dict[str, Any] = Field(default_factory=dict)
    output_schema_json: dict[str, Any] | None = None
    # 8. Permissions
    required_permissions: RequiredPermissionsContract = Field(
        default_factory=RequiredPermissionsContract
    )
    # 9. Tenant/Store Scope Support
    scope_support: ScopeSupport = "store_required"
    # 10 & 11. R/W Classification & Side Effects
    rw_classification: RWClassification = "write"
    side_effect_class: SideEffectClass = "none"
    # 12. Idempotency
    idempotency_mode: IdempotencyMode = "required_key"
    # 13. Timeouts & Retries
    timeout_retry_policy: TimeoutRetryPolicyContract = Field(
        default_factory=TimeoutRetryPolicyContract
    )
    # 14. Verification
    verification_mode: VerificationMode = "none"
    # 15. Dependencies
    dependencies_json: DependenciesContract = Field(default_factory=DependenciesContract)
    # 16. Autonomy Eligibility
    autonomy_eligibility: AutonomyEligibility = "h_approval_required"
    # 17. Approval Requirements
    approval_requirements: ApprovalRequirementsContract = Field(
        default_factory=ApprovalRequirementsContract
    )
    # 18. Risk Level
    risk_level: RiskLevel = "high"
    # 19. Audit Metadata
    audit_metadata_json: AuditMetadataContract = Field(default_factory=AuditMetadataContract)
    # Optional UI hints
    ui_metadata_json: dict[str, Any] = Field(default_factory=dict)

    @field_validator("capability_key")
    @classmethod
    def _validate_capability_key(cls, value: str) -> str:
        if not _CAPABILITY_KEY_RE.match(value):
            raise ValueError(
                "capability_key must match '<source>.<namespace>.<operation>' "
                "with source in (internal, mcp, analytics, platform)."
            )
        return value

    @field_validator("input_schema_json")
    @classmethod
    def _validate_input_schema(cls, value: dict[str, Any]) -> dict[str, Any]:
        err = _validate_json_schema(value, "input_schema_json")
        if err is not None:
            raise ValueError(err)
        return value

    @field_validator("output_schema_json")
    @classmethod
    def _validate_output_schema(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        if value is not None:
            err = _validate_json_schema(value, "output_schema_json")
            if err is not None:
                raise ValueError(err)
        return value

    @model_validator(mode="after")
    def _validate_cross_field_invariants(self) -> "UniversalCapabilityContract":
        source_prefix = self.capability_key.split(".", 1)[0]
        if source_prefix != self.capability_source:
            raise ValueError(
                f"capability_key prefix '{source_prefix}' must match "
                f"capability_source '{self.capability_source}'."
            )
        if self.is_enabled and self.lifecycle_status != "enabled":
            raise ValueError("is_enabled=True requires lifecycle_status='enabled'.")
        if self.is_enabled and self.version_status != "published":
            raise ValueError("is_enabled=True requires version_status='published'.")
        if (
            self.rw_classification == "write" or self.idempotency_mode == "non_idempotent"
        ) and self.timeout_retry_policy.max_retries > 0:
            raise ValueError(
                "Write or non_idempotent capabilities must have max_retries = 0."
            )
        if self.rw_classification == "read_only" and self.side_effect_class != "none":
            raise ValueError("read_only capabilities must have side_effect_class='none'.")
        if not self.required_permissions.roles:
            raise ValueError("required_permissions.roles must contain at least one role.")

        # Risk & approval invariants
        if (
            self.risk_level in {"high", "critical"}
            and self.rw_classification == "write"
            and self.autonomy_eligibility not in {"h_approval_required", "manual_only"}
        ):
            raise ValueError(
                "High/critical risk write capabilities must require h_approval_required "
                "or manual_only autonomy_eligibility."
            )
        if (
            self.side_effect_class == "financial_commitment"
            and self.autonomy_eligibility not in {"h_approval_required", "manual_only"}
        ):
            raise ValueError(
                "financial_commitment capabilities must require h_approval_required "
                "or manual_only autonomy_eligibility."
            )
        if (
            self.autonomy_eligibility == "h_approval_required"
            and self.approval_requirements.default_class == "A"
        ):
            raise ValueError(
                "h_approval_required capabilities cannot specify approval default_class='A'."
            )

        # Source-specific invariants
        if self.capability_source == "analytics":
            if self.rw_classification != "read_only":
                raise ValueError("analytics capabilities must be read_only.")
            if self.risk_level in {"high", "critical"}:
                raise ValueError("analytics capabilities cannot have high or critical risk_level.")
            if self.verification_mode != "none":
                raise ValueError("analytics capabilities must use verification_mode='none'.")
            if self.autonomy_eligibility not in {"auto_eligible", "confirm_only"}:
                raise ValueError(
                    "analytics capabilities must use auto_eligible or confirm_only autonomy."
                )
            if self.dependencies_json.mcp_server_id is not None:
                raise ValueError("analytics capabilities cannot depend on an MCP server.")
            if "system_worker" in self.required_permissions.roles:
                raise ValueError("analytics capabilities cannot grant access to system_worker.")
        elif self.capability_source == "mcp":
            if self.dependencies_json.requires_analytics_pool:
                raise ValueError("mcp capabilities cannot require the analytics_readonly pool.")
            if (
                self.rw_classification == "write"
                and self.idempotency_mode == "non_idempotent"
                and self.verification_mode == "none"
            ):
                raise ValueError(
                    "non_idempotent MCP write capabilities cannot use verification_mode='none'."
                )
        elif self.capability_source in {"internal", "platform"}:
            if self.dependencies_json.mcp_server_id is not None:
                raise ValueError(
                    f"{self.capability_source} capabilities cannot depend on an MCP server."
                )
            if self.side_effect_class == "external_mcp":
                raise ValueError(
                    f"{self.capability_source} capabilities cannot have "
                    "side_effect_class='external_mcp'."
                )
            if self.verification_mode == "mcp_verification_hook":
                raise ValueError(
                    f"{self.capability_source} capabilities cannot use "
                    "verification_mode='mcp_verification_hook'."
                )
        return self

    def compute_schema_hash(self) -> str:
        """Compute deterministic schema hash for this contract."""
        return compute_schema_hash(self.input_schema_json, self.output_schema_json)

    def compute_spec_hash(self) -> str:
        """Compute deterministic SHA-256 spec hash over the immutable version contract."""
        return compute_sha256_hex(
            {
                "capability_key": self.capability_key,
                "version_number": self.version_number,
                "rw_classification": self.rw_classification,
                "side_effect_class": self.side_effect_class,
                "risk_level": self.risk_level,
                "autonomy_eligibility": self.autonomy_eligibility,
                "scope_support": self.scope_support,
                "idempotency_mode": self.idempotency_mode,
                "verification_mode": self.verification_mode,
                "required_permissions": self.required_permissions.model_dump(mode="json"),
                "input_schema": self.input_schema_json,
                "output_schema": self.output_schema_json,
                "timeout_retry_policy": self.timeout_retry_policy.model_dump(mode="json"),
                "dependencies": self.dependencies_json.model_dump(mode="json"),
                "approval_requirements": self.approval_requirements.model_dump(mode="json"),
                "audit_metadata": self.audit_metadata_json.model_dump(mode="json"),
            }
        )


class CapabilityRegisterRequest(BaseModel):
    """Input payload to register a new capability (enters 'registered' / 'draft')."""

    contract: UniversalCapabilityContract
    organization_id: uuid.UUID | None = None
    store_id: uuid.UUID | None = None
    mcp_tool_id: uuid.UUID | None = None
    creation_source: CreationSource = "api"


class CapabilityVersionCreateRequest(BaseModel):
    """Input payload to create a new draft version for an existing capability."""

    contract: UniversalCapabilityContract


class CapabilityDefinitionRead(BaseModel):
    """Serialized capability definition record."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID | None
    store_id: uuid.UUID | None
    capability_key: str
    name: str
    description: str | None
    capability_source: str
    department: str
    category: str
    mcp_tool_id: uuid.UUID | None
    lifecycle_status: str
    is_enabled: bool
    active_version_id: uuid.UUID | None
    creation_source: str
    deprecated_at: datetime | None
    sunset_at: datetime | None
    replacement_capability_key: str | None
    created_at: datetime
    updated_at: datetime


class CapabilityVersionRead(BaseModel):
    """Serialized capability version record."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID | None
    store_id: uuid.UUID | None
    capability_definition_id: uuid.UUID
    version_number: int
    version_status: str
    rw_classification: str
    side_effect_class: str
    risk_level: str
    autonomy_eligibility: str
    scope_support: str
    idempotency_mode: str
    verification_mode: str
    required_permissions_json: dict[str, Any]
    input_schema_json: dict[str, Any]
    output_schema_json: dict[str, Any] | None
    timeout_retry_policy_json: dict[str, Any]
    dependencies_json: dict[str, Any]
    approval_requirements_json: dict[str, Any]
    audit_metadata_json: dict[str, Any]
    ui_metadata_json: dict[str, Any]
    schema_hash: str
    spec_hash: str
    approved_by_user_id: uuid.UUID | None
    approved_at: datetime | None
    published_at: datetime | None
    created_at: datetime


class CapabilityHealthRead(BaseModel):
    """Serialized capability health record."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    capability_definition_id: uuid.UUID
    organization_id: uuid.UUID | None
    store_id: uuid.UUID | None
    health_status: str
    consecutive_failures: int
    circuit_open_until: datetime | None
    last_checked_at: datetime | None
    last_success_at: datetime | None
    last_error_code: str | None
    updated_at: datetime


class PlannerCapabilityItem(BaseModel):
    """Filtered capability representation exposed to Planner / Activity Builder."""

    definition_id: uuid.UUID
    version_id: uuid.UUID
    capability_key: str
    name: str
    description: str | None
    is_untrusted_description: bool = False
    capability_source: str
    department: str
    category: str
    rw_classification: str
    risk_level: str
    autonomy_eligibility: str
    scope_support: str
    idempotency_mode: str
    verification_mode: str
    input_schema_json: dict[str, Any]
    output_schema_json: dict[str, Any] | None
    health_status: str
    spec_hash: str

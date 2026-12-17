"""Capability Registry ORM models (Phase 2 Milestone B.1)."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

_DEPARTMENT_CHECK = (
    "department IN ("
    "'sales_revenue', 'inventory', 'warehouse_supply_chain', 'procurement_suppliers', "
    "'employee_hr', 'expiry_waste', 'pricing_promotions', 'finance_profitability', "
    "'store_operations', 'risk_anomaly', 'reporting_bi', 'custom'"
    ")"
)


class CapabilityDefinition(Base):
    """Canonical capability identity, ownership, and lifecycle state across all 4 sources."""

    __tablename__ = "capability_definitions"
    __table_args__ = (
        CheckConstraint(
            "organization_id IS NOT NULL OR store_id IS NULL",
            name="ck_cap_defs_global_null_store",
        ),
        CheckConstraint(
            "capability_source IN ('internal', 'mcp', 'analytics', 'platform')",
            name="ck_cap_defs_source",
        ),
        CheckConstraint(_DEPARTMENT_CHECK, name="ck_cap_defs_department"),
        CheckConstraint(
            "(capability_source = 'mcp' AND mcp_tool_id IS NOT NULL) "
            "OR (capability_source != 'mcp' AND mcp_tool_id IS NULL)",
            name="ck_cap_defs_mcp_tool_binding",
        ),
        CheckConstraint(
            "lifecycle_status IN ("
            "'registered', 'validated', 'authorized', 'enabled', "
            "'disabled', 'deprecated', 'retired'"
            ")",
            name="ck_cap_defs_lifecycle_status",
        ),
        CheckConstraint(
            "NOT is_enabled OR lifecycle_status = 'enabled'",
            name="ck_cap_defs_enabled_requires_status",
        ),
        CheckConstraint(
            "creation_source IN ('system_seed', 'mcp_discovery', 'api', 'config')",
            name="ck_cap_defs_creation_source",
        ),
        ForeignKeyConstraint(
            ["organization_id", "store_id"],
            ["stores.organization_id", "stores.id"],
            ondelete="RESTRICT",
            name="fk_cap_defs_org_store",
        ),
        UniqueConstraint(
            "id",
            "organization_id",
            "store_id",
            name="uq_cap_defs_id_org_store",
            postgresql_nulls_not_distinct=True,
        ),
        Index(
            "ix_cap_defs_planner_lookup",
            "organization_id",
            "store_id",
            "is_enabled",
            "department",
            "capability_source",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=True,
    )
    store_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    capability_key: Mapped[str] = mapped_column(String(160), nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    capability_source: Mapped[str] = mapped_column(String(24), nullable=False)
    department: Mapped[str] = mapped_column(String(64), nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    mcp_tool_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("mcp_tools.id", ondelete="RESTRICT"),
        nullable=True,
    )
    lifecycle_status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="registered", server_default=text("'registered'")
    )
    is_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    active_version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "capability_versions.id",
            ondelete="SET NULL",
            name="fk_cap_defs_active_version_same_def",
            use_alter=True,
        ),
        nullable=True,
    )
    creation_source: Mapped[str] = mapped_column(
        String(24), nullable=False, default="api", server_default=text("'api'")
    )
    deprecated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    sunset_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    replacement_capability_key: Mapped[str | None] = mapped_column(String(160), nullable=True)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class CapabilityVersion(Base):
    """Immutable published capability contract snapshot."""

    __tablename__ = "capability_versions"
    __table_args__ = (
        CheckConstraint(
            "organization_id IS NOT NULL OR store_id IS NULL",
            name="ck_cap_vers_global_null_store",
        ),
        CheckConstraint("version_number >= 1", name="ck_cap_vers_number_pos"),
        CheckConstraint("version_status IN ('draft', 'published')", name="ck_cap_vers_status"),
        CheckConstraint(
            "rw_classification IN ('read_only', 'write')",
            name="ck_cap_vers_rw_classification",
        ),
        CheckConstraint(
            "side_effect_class IN ("
            "'none', 'internal_reversible', 'internal_irreversible', "
            "'external_mcp', 'notification', 'financial_commitment'"
            ")",
            name="ck_cap_vers_side_effect_class",
        ),
        CheckConstraint(
            "risk_level IN ('low', 'medium', 'high', 'critical')",
            name="ck_cap_vers_risk_level",
        ),
        CheckConstraint(
            "autonomy_eligibility IN ("
            "'auto_eligible', 'confirm_only', 'h_approval_required', 'manual_only'"
            ")",
            name="ck_cap_vers_autonomy_eligibility",
        ),
        CheckConstraint(
            "scope_support IN ('store_required', 'org_or_store', 'org_only')",
            name="ck_cap_vers_scope_support",
        ),
        CheckConstraint(
            "idempotency_mode IN ('native_idempotent', 'required_key', 'non_idempotent')",
            name="ck_cap_vers_idempotency_mode",
        ),
        CheckConstraint(
            "verification_mode IN ("
            "'none', 'db_read_back', 'mcp_verification_hook', 'operator_reconciliation'"
            ")",
            name="ck_cap_vers_verification_mode",
        ),
        UniqueConstraint("capability_definition_id", "version_number", name="uq_cap_vers_def_num"),
        UniqueConstraint("capability_definition_id", "id", name="uq_cap_vers_def_id"),
        ForeignKeyConstraint(
            ["capability_definition_id", "organization_id", "store_id"],
            [
                "capability_definitions.id",
                "capability_definitions.organization_id",
                "capability_definitions.store_id",
            ],
            ondelete="RESTRICT",
            name="fk_cap_vers_parent_scope",
        ),
        Index("ix_cap_vers_def_status", "capability_definition_id", "version_status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=True,
    )
    store_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    capability_definition_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("capability_definitions.id", ondelete="RESTRICT"),
        nullable=False,
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    version_status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="draft", server_default=text("'draft'")
    )
    rw_classification: Mapped[str] = mapped_column(String(16), nullable=False)
    side_effect_class: Mapped[str] = mapped_column(String(32), nullable=False)
    risk_level: Mapped[str] = mapped_column(String(16), nullable=False)
    autonomy_eligibility: Mapped[str] = mapped_column(String(32), nullable=False)
    scope_support: Mapped[str] = mapped_column(String(24), nullable=False)
    idempotency_mode: Mapped[str] = mapped_column(String(24), nullable=False)
    verification_mode: Mapped[str] = mapped_column(String(32), nullable=False)
    required_permissions_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default="{}"
    )
    input_schema_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default="{}"
    )
    output_schema_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    timeout_retry_policy_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default="{}"
    )
    dependencies_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default="{}"
    )
    approval_requirements_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default="{}"
    )
    audit_metadata_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default="{}"
    )
    ui_metadata_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default="{}"
    )
    schema_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    spec_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    approved_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class CapabilityHealth(Base):
    """Mutable operational health and circuit-breaker state for a capability."""

    __tablename__ = "capability_health"
    __table_args__ = (
        CheckConstraint(
            "organization_id IS NOT NULL OR store_id IS NULL",
            name="ck_cap_health_global_null_store",
        ),
        CheckConstraint(
            "health_status IN ('healthy', 'degraded', 'unavailable', 'circuit_open')",
            name="ck_cap_health_status",
        ),
        CheckConstraint("consecutive_failures >= 0", name="ck_cap_health_failures_nonneg"),
        ForeignKeyConstraint(
            ["organization_id", "store_id"],
            ["stores.organization_id", "stores.id"],
            ondelete="RESTRICT",
            name="fk_cap_health_org_store",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    capability_definition_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("capability_definitions.id", ondelete="CASCADE"),
        nullable=False,
    )
    organization_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=True,
    )
    store_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    health_status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="healthy", server_default=text("'healthy'")
    )
    consecutive_failures: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    circuit_open_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


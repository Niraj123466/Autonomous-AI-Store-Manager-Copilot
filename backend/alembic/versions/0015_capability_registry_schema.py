"""Create Capability Registry and Policy Engine schema (Phase 2 Milestone B.1).

Revision ID: 0015_capability_registry_schema
Revises: 0014_worker_claim_stage
Create Date: 2026-12-20 18:00:00.000000
"""

import hashlib
import json
import uuid
from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0015_capability_registry_schema"
down_revision: str | Sequence[str] | None = "0014_worker_claim_stage"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ZERO_UUID = "00000000-0000-0000-0000-000000000000"

_DEPARTMENT_CHECK = (
    "department IN ("
    "'sales_revenue', 'inventory', 'warehouse_supply_chain', 'procurement_suppliers', "
    "'employee_hr', 'expiry_waste', 'pricing_promotions', 'finance_profitability', "
    "'store_operations', 'risk_anomaly', 'reporting_bi', 'custom'"
    ")"
)

_BUILTIN_CAPABILITIES: tuple[dict[str, Any], ...] = (
    {
        "capability_key": "internal.pos.get_daily_summary",
        "name": "Get Daily POS Sales Summary",
        "description": "Retrieve store daily POS sales summary and target comparison (MON-01).",
        "capability_source": "internal",
        "department": "sales_revenue",
        "category": "pos_analytics",
        "rw_classification": "read_only",
        "side_effect_class": "none",
        "risk_level": "low",
        "autonomy_eligibility": "auto_eligible",
        "scope_support": "store_required",
        "idempotency_mode": "native_idempotent",
        "verification_mode": "none",
        "required_permissions": {"roles": ["Administrator", "Manager", "system_worker"], "scopes": ["sales:read"]},
        "input_schema": {
            "type": "object",
            "properties": {"business_date": {"type": "string", "format": "date"}},
            "additionalProperties": False,
        },
        "output_schema": {
            "type": "object",
            "properties": {
                "total_sales": {"type": "number"},
                "target_sales": {"type": "number"},
                "shortfall_pct": {"type": "number"},
            },
        },
    },
    {
        "capability_key": "internal.wms.list_inventory",
        "name": "List Store Inventory Balances",
        "description": "Inspect warehouse and shelf inventory levels against reorder thresholds (MON-05).",
        "capability_source": "internal",
        "department": "inventory",
        "category": "stock_monitoring",
        "rw_classification": "read_only",
        "side_effect_class": "none",
        "risk_level": "low",
        "autonomy_eligibility": "auto_eligible",
        "scope_support": "store_required",
        "idempotency_mode": "native_idempotent",
        "verification_mode": "none",
        "required_permissions": {"roles": ["Administrator", "Manager", "system_worker"], "scopes": ["inventory:read"]},
        "input_schema": {
            "type": "object",
            "properties": {"sku_id": {"type": "string"}, "low_stock_only": {"type": "boolean"}},
            "additionalProperties": False,
        },
        "output_schema": {"type": "object", "properties": {"items": {"type": "array"}}},
    },
    {
        "capability_key": "internal.erp.list_purchase_orders",
        "name": "List Purchase Orders",
        "description": "Inspect open and overdue supplier purchase orders (MON-07).",
        "capability_source": "internal",
        "department": "procurement_suppliers",
        "category": "supply_monitoring",
        "rw_classification": "read_only",
        "side_effect_class": "none",
        "risk_level": "low",
        "autonomy_eligibility": "auto_eligible",
        "scope_support": "store_required",
        "idempotency_mode": "native_idempotent",
        "verification_mode": "none",
        "required_permissions": {"roles": ["Administrator", "Manager", "system_worker"], "scopes": ["procurement:read"]},
        "input_schema": {
            "type": "object",
            "properties": {"status": {"type": "string"}},
            "additionalProperties": False,
        },
        "output_schema": {"type": "object", "properties": {"purchase_orders": {"type": "array"}}},
    },
    {
        "capability_key": "internal.hr.get_coverage_report",
        "name": "Get Employee Shift Coverage Report",
        "description": "Inspect scheduled employee shifts against coverage requirements (MON-09).",
        "capability_source": "internal",
        "department": "employee_hr",
        "category": "workforce_monitoring",
        "rw_classification": "read_only",
        "side_effect_class": "none",
        "risk_level": "low",
        "autonomy_eligibility": "auto_eligible",
        "scope_support": "store_required",
        "idempotency_mode": "native_idempotent",
        "verification_mode": "none",
        "required_permissions": {"roles": ["Administrator", "Manager", "system_worker"], "scopes": ["hr:read"]},
        "input_schema": {
            "type": "object",
            "properties": {"lookahead_days": {"type": "integer", "minimum": 1, "maximum": 30}},
            "additionalProperties": False,
        },
        "output_schema": {"type": "object", "properties": {"deficits": {"type": "array"}}},
    },
    {
        "capability_key": "internal.monitoring.rank_unresolved_issues",
        "name": "Rank Unresolved Operational Issues",
        "description": "Deterministically rank open monitoring findings, overdue tasks, and tickets (MON-10).",
        "capability_source": "internal",
        "department": "risk_anomaly",
        "category": "prioritization",
        "rw_classification": "read_only",
        "side_effect_class": "none",
        "risk_level": "low",
        "autonomy_eligibility": "auto_eligible",
        "scope_support": "store_required",
        "idempotency_mode": "native_idempotent",
        "verification_mode": "none",
        "required_permissions": {"roles": ["Administrator", "Manager", "system_worker"], "scopes": ["monitoring:read"]},
        "input_schema": {
            "type": "object",
            "properties": {"limit": {"type": "integer", "minimum": 1, "maximum": 100}},
            "additionalProperties": False,
        },
        "output_schema": {"type": "object", "properties": {"ranked_issues": {"type": "array"}}},
    },
    {
        "capability_key": "internal.wms.replenish_shelf",
        "name": "Replenish Shelf Inventory",
        "description": "Move stock from backroom to shelf for a SKU (AUT-11).",
        "capability_source": "internal",
        "department": "inventory",
        "category": "replenishment",
        "rw_classification": "write",
        "side_effect_class": "internal_reversible",
        "risk_level": "low",
        "autonomy_eligibility": "auto_eligible",
        "scope_support": "store_required",
        "idempotency_mode": "required_key",
        "verification_mode": "db_read_back",
        "required_permissions": {"roles": ["Administrator", "Manager", "system_worker"], "scopes": ["inventory:write", "wms:replenish"]},
        "input_schema": {
            "type": "object",
            "required": ["sku_id", "quantity"],
            "properties": {
                "sku_id": {"type": "string", "format": "uuid"},
                "quantity": {"type": "integer", "minimum": 1},
            },
            "additionalProperties": False,
        },
        "output_schema": {
            "type": "object",
            "properties": {"movement_id": {"type": "string"}, "quantity_moved": {"type": "integer"}},
        },
    },
    {
        "capability_key": "internal.erp.create_purchase_order",
        "name": "Create Supplier Purchase Order",
        "description": "Create an external supplier purchase order requiring formal H-approval (AUT-12).",
        "capability_source": "internal",
        "department": "procurement_suppliers",
        "category": "purchasing",
        "rw_classification": "write",
        "side_effect_class": "financial_commitment",
        "risk_level": "high",
        "autonomy_eligibility": "h_approval_required",
        "scope_support": "store_required",
        "idempotency_mode": "required_key",
        "verification_mode": "db_read_back",
        "required_permissions": {"roles": ["Administrator", "Manager", "system_worker"], "scopes": ["procurement:write"]},
        "input_schema": {
            "type": "object",
            "required": ["sku_id", "supplier_id", "quantity"],
            "properties": {
                "sku_id": {"type": "string", "format": "uuid"},
                "supplier_id": {"type": "string", "format": "uuid"},
                "quantity": {"type": "integer", "minimum": 1},
            },
            "additionalProperties": False,
        },
        "output_schema": {
            "type": "object",
            "properties": {"purchase_order_id": {"type": "string"}, "status": {"type": "string"}},
        },
    },
    {
        "capability_key": "internal.wms.transfer_stock",
        "name": "Inter-Warehouse Stock Transfer",
        "description": "Transfer stock between warehouses requiring formal H-approval; precedes AUT-12 (AUT-13).",
        "capability_source": "internal",
        "department": "warehouse_supply_chain",
        "category": "stock_transfer",
        "rw_classification": "write",
        "side_effect_class": "internal_reversible",
        "risk_level": "high",
        "autonomy_eligibility": "h_approval_required",
        "scope_support": "store_required",
        "idempotency_mode": "required_key",
        "verification_mode": "db_read_back",
        "required_permissions": {"roles": ["Administrator", "Manager", "system_worker"], "scopes": ["warehouse:write"]},
        "input_schema": {
            "type": "object",
            "required": ["sku_id", "source_warehouse_id", "target_warehouse_id", "quantity"],
            "properties": {
                "sku_id": {"type": "string", "format": "uuid"},
                "source_warehouse_id": {"type": "string", "format": "uuid"},
                "target_warehouse_id": {"type": "string", "format": "uuid"},
                "quantity": {"type": "integer", "minimum": 1},
            },
            "additionalProperties": False,
        },
        "output_schema": {
            "type": "object",
            "properties": {"transfer_request_id": {"type": "string"}, "status": {"type": "string"}},
        },
    },
    {
        "capability_key": "internal.task_desk.create_ticket",
        "name": "Create Customer Service Ticket",
        "description": "Create an operational service ticket for customer complaints (AUT-22).",
        "capability_source": "internal",
        "department": "store_operations",
        "category": "ticketing",
        "rw_classification": "write",
        "side_effect_class": "internal_reversible",
        "risk_level": "low",
        "autonomy_eligibility": "auto_eligible",
        "scope_support": "store_required",
        "idempotency_mode": "required_key",
        "verification_mode": "db_read_back",
        "required_permissions": {"roles": ["Administrator", "Manager", "system_worker"], "scopes": ["task_desk:write"]},
        "input_schema": {
            "type": "object",
            "required": ["title", "description"],
            "properties": {
                "title": {"type": "string", "minLength": 1},
                "description": {"type": "string", "minLength": 1},
                "priority": {"type": "string", "enum": ["low", "medium", "high", "urgent"]},
            },
            "additionalProperties": False,
        },
        "output_schema": {"type": "object", "properties": {"ticket_id": {"type": "string"}}},
    },
    {
        "capability_key": "internal.task_desk.escalate_task",
        "name": "Escalate Overdue Operational Task",
        "description": "Escalate an overdue operational task and notify store manager (AUT-30).",
        "capability_source": "internal",
        "department": "store_operations",
        "category": "escalation",
        "rw_classification": "write",
        "side_effect_class": "notification",
        "risk_level": "low",
        "autonomy_eligibility": "auto_eligible",
        "scope_support": "store_required",
        "idempotency_mode": "required_key",
        "verification_mode": "db_read_back",
        "required_permissions": {"roles": ["Administrator", "Manager", "system_worker"], "scopes": ["task_desk:write"]},
        "input_schema": {
            "type": "object",
            "required": ["task_id"],
            "properties": {
                "task_id": {"type": "string", "format": "uuid"},
                "reason": {"type": "string"},
            },
            "additionalProperties": False,
        },
        "output_schema": {"type": "object", "properties": {"escalation_level": {"type": "integer"}}},
    },
    {
        "capability_key": "analytics.query.execute",
        "name": "Execute Curated Analytics Query",
        "description": "Run a read-only SQL query against curated analytics.v_* views via analytics_readonly pool.",
        "capability_source": "analytics",
        "department": "reporting_bi",
        "category": "analytics_query",
        "rw_classification": "read_only",
        "side_effect_class": "none",
        "risk_level": "low",
        "autonomy_eligibility": "auto_eligible",
        "scope_support": "org_or_store",
        "idempotency_mode": "native_idempotent",
        "verification_mode": "none",
        "required_permissions": {"roles": ["Administrator", "Manager"], "scopes": ["analytics:read"]},
        "input_schema": {
            "type": "object",
            "required": ["sql"],
            "properties": {"sql": {"type": "string", "minLength": 1}},
            "additionalProperties": False,
        },
        "output_schema": {"type": "object", "properties": {"rows": {"type": "array"}}},
    },
    {
        "capability_key": "platform.h_approval.request",
        "name": "Request Formal Human Approval",
        "description": "Create a cryptographically bound HApprovalRequest for high-risk or financial actions.",
        "capability_source": "platform",
        "department": "store_operations",
        "category": "governance",
        "rw_classification": "write",
        "side_effect_class": "internal_reversible",
        "risk_level": "low",
        "autonomy_eligibility": "auto_eligible",
        "scope_support": "store_required",
        "idempotency_mode": "required_key",
        "verification_mode": "db_read_back",
        "required_permissions": {"roles": ["Administrator", "Manager", "system_worker"], "scopes": ["governance:request_approval"]},
        "input_schema": {
            "type": "object",
            "required": ["activity_code", "target_type", "target_id"],
            "properties": {
                "activity_code": {"type": "string"},
                "target_type": {"type": "string"},
                "target_id": {"type": "string", "format": "uuid"},
            },
            "additionalProperties": False,
        },
        "output_schema": {"type": "object", "properties": {"h_approval_request_id": {"type": "string"}}},
    },
)


def _deterministic_cap_ids(capability_key: str) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID]:
    def_id = uuid.uuid5(uuid.NAMESPACE_DNS, f"asm.capability_definition.{capability_key}")
    ver_id = uuid.uuid5(uuid.NAMESPACE_DNS, f"asm.capability_version.{capability_key}.v1")
    health_id = uuid.uuid5(uuid.NAMESPACE_DNS, f"asm.capability_health.{capability_key}")
    return def_id, ver_id, health_id


def _canonical_hash(payload: Any) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _apply_scope_rls(table: str, *, allow_global_select: bool) -> None:
    global_clause = "organization_id IS NULL OR " if allow_global_select else ""
    op.execute(
        f"""
        CREATE POLICY rls_tenant_select ON public.{table}
        FOR SELECT
        USING (
            {global_clause}(
                organization_id = security_ctx.current_org_id()
                AND (
                    security_ctx.current_scope_mode() = 'org_wide'
                    OR store_id IS NULL
                    OR store_id = security_ctx.current_store_id()
                )
            )
        );
        CREATE POLICY rls_tenant_write ON public.{table}
        FOR ALL
        USING (
            organization_id IS NOT NULL
            AND organization_id = security_ctx.current_org_id()
            AND (
                (
                    store_id IS NULL
                    AND security_ctx.current_role() IN ('Administrator', 'system_sync', 'system_worker')
                )
                OR (
                    store_id IS NOT NULL
                    AND (
                        security_ctx.current_scope_mode() = 'org_wide'
                        OR store_id = security_ctx.current_store_id()
                    )
                )
            )
        )
        WITH CHECK (
            organization_id IS NOT NULL
            AND organization_id = security_ctx.current_org_id()
            AND (
                (
                    store_id IS NULL
                    AND security_ctx.current_role() IN ('Administrator', 'system_sync', 'system_worker')
                )
                OR (
                    store_id IS NOT NULL
                    AND (
                        security_ctx.current_scope_mode() = 'org_wide'
                        OR store_id = security_ctx.current_store_id()
                    )
                )
            )
        );
        ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY;
        ALTER TABLE public.{table} FORCE ROW LEVEL SECURITY;
        """
    )


def _drop_rls(table: str) -> None:
    op.execute(f"DROP POLICY IF EXISTS rls_tenant_select ON public.{table};")
    op.execute(f"DROP POLICY IF EXISTS rls_tenant_write ON public.{table};")
    op.execute(f"DROP POLICY IF EXISTS rls_tenant_insert ON public.{table};")
    op.execute(f"ALTER TABLE public.{table} NO FORCE ROW LEVEL SECURITY;")
    op.execute(f"ALTER TABLE public.{table} DISABLE ROW LEVEL SECURITY;")


def upgrade() -> None:
    # 1. Extend mcp_servers with immutable server_slug & tenant_context_mode
    op.add_column("mcp_servers", sa.Column("server_slug", sa.String(length=64), nullable=True))
    op.add_column(
        "mcp_servers",
        sa.Column(
            "tenant_context_mode",
            sa.String(length=32),
            nullable=False,
            server_default=sa.text("'unconfigured'"),
        ),
    )
    op.execute(
        """
        UPDATE public.mcp_servers
        SET server_slug = LEFT(
            COALESCE(
                NULLIF(
                    TRIM(BOTH '_' FROM REGEXP_REPLACE(LOWER(COALESCE(NULLIF(config_key, ''), name)), '[^a-z0-9]+', '_', 'g')),
                    ''
                ),
                'mcp_server'
            ),
            55
        ) || '-' || LEFT(id::text, 8)
        WHERE server_slug IS NULL;
        """
    )
    op.alter_column("mcp_servers", "server_slug", nullable=False)
    op.create_check_constraint(
        "ck_mcp_servers_tenant_context_mode",
        "mcp_servers",
        "tenant_context_mode IN ('unconfigured', 'header_bound', 'token_bound', 'single_tenant')",
    )
    op.execute(
        f"""
        CREATE UNIQUE INDEX uq_mcp_servers_org_store_slug_active
        ON public.mcp_servers (
            organization_id,
            COALESCE(store_id, '{_ZERO_UUID}'::uuid),
            server_slug
        )
        WHERE deleted_at IS NULL;
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.prevent_mcp_server_slug_mutation()
        RETURNS TRIGGER
        LANGUAGE plpgsql
        SET search_path = pg_catalog, public
        AS $$
        BEGIN
            IF NEW.server_slug IS DISTINCT FROM OLD.server_slug THEN
                RAISE EXCEPTION 'mcp_servers.server_slug is immutable';
            END IF;
            RETURN NEW;
        END;
        $$;

        CREATE TRIGGER trg_mcp_servers_immutable_slug
        BEFORE UPDATE ON public.mcp_servers
        FOR EACH ROW
        EXECUTE FUNCTION public.prevent_mcp_server_slug_mutation();
        """
    )

    # 2. capability_definitions
    op.create_table(
        "capability_definitions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "organization_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("capability_key", sa.String(length=160), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("capability_source", sa.String(length=24), nullable=False),
        sa.Column("department", sa.String(length=64), nullable=False),
        sa.Column("category", sa.String(length=64), nullable=False),
        sa.Column(
            "mcp_tool_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("mcp_tools.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column(
            "lifecycle_status",
            sa.String(length=24),
            nullable=False,
            server_default=sa.text("'registered'"),
        ),
        sa.Column(
            "is_enabled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("active_version_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "creation_source",
            sa.String(length=24),
            nullable=False,
            server_default=sa.text("'api'"),
        ),
        sa.Column("deprecated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("sunset_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("replacement_capability_key", sa.String(length=160), nullable=True),
        sa.Column(
            "created_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "organization_id IS NOT NULL OR store_id IS NULL",
            name="ck_cap_defs_global_null_store",
        ),
        sa.CheckConstraint(
            "capability_source IN ('internal', 'mcp', 'analytics', 'platform')",
            name="ck_cap_defs_source",
        ),
        sa.CheckConstraint(_DEPARTMENT_CHECK, name="ck_cap_defs_department"),
        sa.CheckConstraint(
            "(capability_source = 'mcp' AND mcp_tool_id IS NOT NULL) "
            "OR (capability_source != 'mcp' AND mcp_tool_id IS NULL)",
            name="ck_cap_defs_mcp_tool_binding",
        ),
        sa.CheckConstraint(
            "lifecycle_status IN ("
            "'registered', 'validated', 'authorized', 'enabled', "
            "'disabled', 'deprecated', 'retired'"
            ")",
            name="ck_cap_defs_lifecycle_status",
        ),
        sa.CheckConstraint(
            "NOT is_enabled OR lifecycle_status = 'enabled'",
            name="ck_cap_defs_enabled_requires_status",
        ),
        sa.CheckConstraint(
            "creation_source IN ('system_seed', 'mcp_discovery', 'api', 'config')",
            name="ck_cap_defs_creation_source",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "store_id"],
            ["stores.organization_id", "stores.id"],
            ondelete="RESTRICT",
            name="fk_cap_defs_org_store",
        ),
    )
    op.execute(
        """
        ALTER TABLE public.capability_definitions
        ADD CONSTRAINT uq_cap_defs_id_org_store
        UNIQUE NULLS NOT DISTINCT (id, organization_id, store_id);
        """
    )
    op.execute(
        f"""
        CREATE UNIQUE INDEX uq_cap_defs_scope_key
        ON public.capability_definitions (
            COALESCE(organization_id, '{_ZERO_UUID}'::uuid),
            COALESCE(store_id, '{_ZERO_UUID}'::uuid),
            capability_key
        )
        WHERE lifecycle_status != 'retired';
        """
    )
    op.create_index(
        "ix_cap_defs_planner_lookup",
        "capability_definitions",
        ["organization_id", "store_id", "is_enabled", "department", "capability_source"],
    )

    # 3. capability_versions
    op.create_table(
        "capability_versions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "organization_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "capability_definition_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("capability_definitions.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column(
            "version_status",
            sa.String(length=24),
            nullable=False,
            server_default=sa.text("'draft'"),
        ),
        sa.Column("rw_classification", sa.String(length=16), nullable=False),
        sa.Column("side_effect_class", sa.String(length=32), nullable=False),
        sa.Column("risk_level", sa.String(length=16), nullable=False),
        sa.Column("autonomy_eligibility", sa.String(length=32), nullable=False),
        sa.Column("scope_support", sa.String(length=24), nullable=False),
        sa.Column("idempotency_mode", sa.String(length=24), nullable=False),
        sa.Column("verification_mode", sa.String(length=32), nullable=False),
        sa.Column(
            "required_permissions_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "input_schema_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "output_schema_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column(
            "timeout_retry_policy_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "dependencies_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "approval_requirements_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "audit_metadata_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "ui_metadata_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("schema_hash", sa.String(length=64), nullable=False),
        sa.Column("spec_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "approved_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "organization_id IS NOT NULL OR store_id IS NULL",
            name="ck_cap_vers_global_null_store",
        ),
        sa.CheckConstraint("version_number >= 1", name="ck_cap_vers_number_pos"),
        sa.CheckConstraint(
            "version_status IN ('draft', 'published')",
            name="ck_cap_vers_status",
        ),
        sa.CheckConstraint(
            "rw_classification IN ('read_only', 'write')",
            name="ck_cap_vers_rw_classification",
        ),
        sa.CheckConstraint(
            "side_effect_class IN ("
            "'none', 'internal_reversible', 'internal_irreversible', "
            "'external_mcp', 'notification', 'financial_commitment'"
            ")",
            name="ck_cap_vers_side_effect_class",
        ),
        sa.CheckConstraint(
            "risk_level IN ('low', 'medium', 'high', 'critical')",
            name="ck_cap_vers_risk_level",
        ),
        sa.CheckConstraint(
            "autonomy_eligibility IN ("
            "'auto_eligible', 'confirm_only', 'h_approval_required', 'manual_only'"
            ")",
            name="ck_cap_vers_autonomy_eligibility",
        ),
        sa.CheckConstraint(
            "scope_support IN ('store_required', 'org_or_store', 'org_only')",
            name="ck_cap_vers_scope_support",
        ),
        sa.CheckConstraint(
            "idempotency_mode IN ('native_idempotent', 'required_key', 'non_idempotent')",
            name="ck_cap_vers_idempotency_mode",
        ),
        sa.CheckConstraint(
            "verification_mode IN ("
            "'none', 'db_read_back', 'mcp_verification_hook', 'operator_reconciliation'"
            ")",
            name="ck_cap_vers_verification_mode",
        ),
        sa.UniqueConstraint(
            "capability_definition_id", "version_number", name="uq_cap_vers_def_num"
        ),
        sa.UniqueConstraint(
            "capability_definition_id", "id", name="uq_cap_vers_def_id"
        ),
        sa.ForeignKeyConstraint(
            ["capability_definition_id", "organization_id", "store_id"],
            [
                "capability_definitions.id",
                "capability_definitions.organization_id",
                "capability_definitions.store_id",
            ],
            ondelete="RESTRICT",
            name="fk_cap_vers_parent_scope",
        ),
    )
    op.create_index(
        "ix_cap_vers_def_status",
        "capability_versions",
        ["capability_definition_id", "version_status"],
    )
    op.execute(
        """
        ALTER TABLE public.capability_definitions
        ADD CONSTRAINT fk_cap_defs_active_version_same_def
        FOREIGN KEY (id, active_version_id)
        REFERENCES public.capability_versions(capability_definition_id, id)
        DEFERRABLE INITIALLY DEFERRED;
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.prevent_published_capability_version_mutation()
        RETURNS TRIGGER
        LANGUAGE plpgsql
        SET search_path = pg_catalog, public
        AS $$
        BEGIN
            IF OLD.version_status = 'published' THEN
                RAISE EXCEPTION 'Published capability versions are immutable';
            END IF;
            IF TG_OP = 'DELETE' THEN
                RETURN OLD;
            END IF;
            RETURN NEW;
        END;
        $$;

        CREATE TRIGGER trg_cap_versions_immutable
        BEFORE UPDATE OR DELETE ON public.capability_versions
        FOR EACH ROW
        EXECUTE FUNCTION public.prevent_published_capability_version_mutation();
        """
    )

    # 4. capability_health
    op.create_table(
        "capability_health",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "capability_definition_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("capability_definitions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "organization_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "health_status",
            sa.String(length=24),
            nullable=False,
            server_default=sa.text("'healthy'"),
        ),
        sa.Column(
            "consecutive_failures",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column("circuit_open_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_success_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error_code", sa.String(length=64), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "organization_id IS NOT NULL OR store_id IS NULL",
            name="ck_cap_health_global_null_store",
        ),
        sa.CheckConstraint(
            "health_status IN ('healthy', 'degraded', 'unavailable', 'circuit_open')",
            name="ck_cap_health_status",
        ),
        sa.CheckConstraint(
            "consecutive_failures >= 0",
            name="ck_cap_health_failures_nonneg",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "store_id"],
            ["stores.organization_id", "stores.id"],
            ondelete="RESTRICT",
            name="fk_cap_health_org_store",
        ),
    )
    op.execute(
        f"""
        CREATE UNIQUE INDEX uq_cap_health_def_scope
        ON public.capability_health (
            capability_definition_id,
            COALESCE(organization_id, '{_ZERO_UUID}'::uuid),
            COALESCE(store_id, '{_ZERO_UUID}'::uuid)
        );
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.enforce_capability_health_parent_scope()
        RETURNS TRIGGER
        LANGUAGE plpgsql
        SET search_path = pg_catalog, public
        AS $$
        DECLARE
            v_def_org UUID;
            v_def_store UUID;
        BEGIN
            SELECT organization_id, store_id
            INTO v_def_org, v_def_store
            FROM public.capability_definitions
            WHERE id = NEW.capability_definition_id;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'Parent capability_definition not found';
            END IF;

            IF v_def_org IS NOT NULL THEN
                IF NEW.organization_id IS DISTINCT FROM v_def_org THEN
                    RAISE EXCEPTION 'capability_health organization_id must match parent capability_definition';
                END IF;
                IF v_def_store IS NOT NULL AND NEW.store_id IS DISTINCT FROM v_def_store THEN
                    RAISE EXCEPTION 'capability_health store_id must match parent capability_definition';
                END IF;
            END IF;

            RETURN NEW;
        END;
        $$;

        CREATE TRIGGER trg_cap_health_parent_scope
        BEFORE INSERT OR UPDATE ON public.capability_health
        FOR EACH ROW
        EXECUTE FUNCTION public.enforce_capability_health_parent_scope();
        """
    )

    # 5. policy_definitions
    op.create_table(
        "policy_definitions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "organization_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("policy_key", sa.String(length=128), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column(
            "status",
            sa.String(length=24),
            nullable=False,
            server_default=sa.text("'draft'"),
        ),
        sa.Column("target_department", sa.String(length=64), nullable=True),
        sa.Column("target_capability_key", sa.String(length=160), nullable=True),
        sa.Column(
            "priority",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("100"),
        ),
        sa.Column(
            "rules_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("spec_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "created_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "published_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint("version_number >= 1", name="ck_policy_defs_version_pos"),
        sa.CheckConstraint(
            "status IN ('draft', 'published', 'disabled', 'archived')",
            name="ck_policy_defs_status",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "store_id"],
            ["stores.organization_id", "stores.id"],
            ondelete="RESTRICT",
            name="fk_policy_defs_org_store",
        ),
    )
    op.execute(
        f"""
        CREATE UNIQUE INDEX uq_policy_defs_scope_key_ver
        ON public.policy_definitions (
            organization_id,
            COALESCE(store_id, '{_ZERO_UUID}'::uuid),
            policy_key,
            version_number
        );
        """
    )

    # 6. policy_evaluation_logs
    op.create_table(
        "policy_evaluation_logs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "organization_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "capability_version_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("capability_versions.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column("capability_key", sa.String(length=160), nullable=False),
        sa.Column(
            "actor_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("actor_role", sa.String(length=32), nullable=False),
        sa.Column("channel", sa.String(length=24), nullable=False),
        sa.Column("outcome", sa.String(length=32), nullable=False),
        sa.Column("reason_code", sa.String(length=64), nullable=False),
        sa.Column("canonical_arguments_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "financial_evidence_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "matched_policy_ids_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "constraints_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "evaluated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "channel IN ('copilot', 'autonomous_worker', 'api')",
            name="ck_policy_eval_logs_channel",
        ),
        sa.CheckConstraint(
            "outcome IN ('ALLOW', 'DENY', 'REQUIRE_APPROVAL', 'ALLOW_WITH_CONSTRAINTS')",
            name="ck_policy_eval_logs_outcome",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "store_id"],
            ["stores.organization_id", "stores.id"],
            ondelete="RESTRICT",
            name="fk_policy_eval_logs_org_store",
        ),
    )
    op.create_index(
        "ix_policy_eval_logs_org_time",
        "policy_evaluation_logs",
        ["organization_id", "store_id", "evaluated_at"],
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.prevent_policy_eval_log_mutation()
        RETURNS TRIGGER
        LANGUAGE plpgsql
        SET search_path = pg_catalog, public
        AS $$
        BEGIN
            RAISE EXCEPTION 'policy_evaluation_logs is append-only';
        END;
        $$;

        CREATE TRIGGER trg_policy_eval_logs_append_only
        BEFORE UPDATE OR DELETE ON public.policy_evaluation_logs
        FOR EACH ROW
        EXECUTE FUNCTION public.prevent_policy_eval_log_mutation();
        """
    )

    # 7. Minimal extensions to action_proposals and h_approval_requests
    op.add_column(
        "action_proposals",
        sa.Column(
            "capability_version_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("capability_versions.id", ondelete="RESTRICT"),
            nullable=True,
        ),
    )
    op.add_column(
        "action_proposals",
        sa.Column(
            "policy_evaluation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("policy_evaluation_logs.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column(
        "h_approval_requests",
        sa.Column(
            "capability_definition_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("capability_definitions.id", ondelete="RESTRICT"),
            nullable=True,
        ),
    )
    op.add_column(
        "h_approval_requests",
        sa.Column(
            "capability_version_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("capability_versions.id", ondelete="RESTRICT"),
            nullable=True,
        ),
    )
    op.add_column(
        "h_approval_requests",
        sa.Column("canonical_arguments_hash", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "h_approval_requests",
        sa.Column(
            "policy_evaluation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("policy_evaluation_logs.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )

    # 8. Grants & Least Privilege
    op.execute(
        "GRANT SELECT, INSERT, UPDATE, DELETE ON public.capability_definitions TO app_runtime;"
    )
    op.execute("GRANT SELECT, INSERT, UPDATE ON public.capability_versions TO app_runtime;")
    op.execute("REVOKE DELETE ON public.capability_versions FROM app_runtime;")
    op.execute(
        "GRANT SELECT, INSERT, UPDATE, DELETE ON public.capability_health TO app_runtime;"
    )
    op.execute(
        "GRANT SELECT, INSERT, UPDATE, DELETE ON public.policy_definitions TO app_runtime;"
    )
    op.execute("GRANT SELECT, INSERT ON public.policy_evaluation_logs TO app_runtime;")
    op.execute(
        "REVOKE UPDATE, DELETE, TRUNCATE ON public.policy_evaluation_logs FROM app_runtime;"
    )
    op.execute(
        "REVOKE ALL ON public.capability_definitions, public.capability_versions, "
        "public.capability_health, public.policy_definitions, public.policy_evaluation_logs "
        "FROM analytics_readonly;"
    )

    # 9. FORCE ROW LEVEL SECURITY
    _apply_scope_rls("capability_definitions", allow_global_select=True)
    _apply_scope_rls("capability_versions", allow_global_select=True)
    _apply_scope_rls("capability_health", allow_global_select=True)
    _apply_scope_rls("policy_definitions", allow_global_select=False)

    op.execute(
        """
        CREATE POLICY rls_tenant_select ON public.policy_evaluation_logs
        FOR SELECT
        USING (
            organization_id = security_ctx.current_org_id()
            AND (
                security_ctx.current_scope_mode() = 'org_wide'
                OR store_id IS NULL
                OR store_id = security_ctx.current_store_id()
            )
        );
        CREATE POLICY rls_tenant_insert ON public.policy_evaluation_logs
        FOR INSERT
        WITH CHECK (
            organization_id = security_ctx.current_org_id()
            AND (
                security_ctx.current_scope_mode() = 'org_wide'
                OR store_id IS NULL
                OR store_id = security_ctx.current_store_id()
            )
        );
        ALTER TABLE public.policy_evaluation_logs ENABLE ROW LEVEL SECURITY;
        ALTER TABLE public.policy_evaluation_logs FORCE ROW LEVEL SECURITY;
        """
    )

    # 10. Idempotent seed of built-in global capability templates (organization_id IS NULL)
    seed_builtin_capabilities(op.get_bind())


def seed_builtin_capabilities(conn: sa.Connection) -> None:
    """Idempotently seed global built-in capability templates (organization_id IS NULL)."""
    for item in _BUILTIN_CAPABILITIES:
        def_id, ver_id, health_id = _deterministic_cap_ids(item["capability_key"])
        input_schema_str = json.dumps(item["input_schema"], sort_keys=True, separators=(",", ":"))
        output_schema_str = json.dumps(item["output_schema"], sort_keys=True, separators=(",", ":"))
        schema_hash = _canonical_hash(
            {"input_schema": item["input_schema"], "output_schema": item["output_schema"]}
        )
        req_perms_str = json.dumps(
            item["required_permissions"], sort_keys=True, separators=(",", ":")
        )
        timeout_policy = {
            "timeout_seconds": 15.0,
            "connect_timeout_seconds": 5.0,
            "max_retries": 0 if item["rw_classification"] == "write" else 2,
            "retry_on_read_only_only": True,
        }
        timeout_str = json.dumps(timeout_policy, sort_keys=True, separators=(",", ":"))
        approval_reqs = {
            "default_class": "H" if item["autonomy_eligibility"] == "h_approval_required" else "none",
            "require_initiator_confirm": item["rw_classification"] == "write",
        }
        approval_str = json.dumps(approval_reqs, sort_keys=True, separators=(",", ":"))
        audit_meta = {
            "visibility_scope": "store_policy_permitted",
            "redact_fields": [],
            "audit_input_args": True,
            "audit_output_summary": True,
        }
        audit_str = json.dumps(audit_meta, sort_keys=True, separators=(",", ":"))
        spec_hash = _canonical_hash(
            {
                "capability_key": item["capability_key"],
                "version_number": 1,
                "rw_classification": item["rw_classification"],
                "side_effect_class": item["side_effect_class"],
                "risk_level": item["risk_level"],
                "autonomy_eligibility": item["autonomy_eligibility"],
                "scope_support": item["scope_support"],
                "idempotency_mode": item["idempotency_mode"],
                "verification_mode": item["verification_mode"],
                "required_permissions": item["required_permissions"],
                "input_schema": item["input_schema"],
                "output_schema": item["output_schema"],
                "timeout_retry_policy": timeout_policy,
                "approval_requirements": approval_reqs,
                "audit_metadata": audit_meta,
            }
        )

        conn.execute(
            sa.text(
                """
                INSERT INTO public.capability_definitions (
                    id, organization_id, store_id, capability_key, name, description,
                    capability_source, department, category, mcp_tool_id,
                    lifecycle_status, is_enabled, active_version_id, creation_source
                ) VALUES (
                    :id, NULL, NULL, :capability_key, :name, :description,
                    :capability_source, :department, :category, NULL,
                    'enabled', true, NULL, 'system_seed'
                )
                ON CONFLICT DO NOTHING;
                """
            ),
            {
                "id": def_id,
                "capability_key": item["capability_key"],
                "name": item["name"],
                "description": item["description"],
                "capability_source": item["capability_source"],
                "department": item["department"],
                "category": item["category"],
            },
        )
        conn.execute(
            sa.text(
                """
                INSERT INTO public.capability_versions (
                    id, organization_id, store_id, capability_definition_id,
                    version_number, version_status, rw_classification, side_effect_class,
                    risk_level, autonomy_eligibility, scope_support, idempotency_mode,
                    verification_mode, required_permissions_json, input_schema_json,
                    output_schema_json, timeout_retry_policy_json, approval_requirements_json,
                    audit_metadata_json, schema_hash, spec_hash, approved_at, published_at
                ) VALUES (
                    :ver_id, NULL, NULL, :def_id,
                    1, 'published', :rw_classification, :side_effect_class,
                    :risk_level, :autonomy_eligibility, :scope_support, :idempotency_mode,
                    :verification_mode, CAST(:req_perms AS jsonb), CAST(:input_schema AS jsonb),
                    CAST(:output_schema AS jsonb), CAST(:timeout_policy AS jsonb),
                    CAST(:approval_reqs AS jsonb), CAST(:audit_meta AS jsonb),
                    :schema_hash, :spec_hash, now(), now()
                )
                ON CONFLICT DO NOTHING;
                """
            ),
            {
                "ver_id": ver_id,
                "def_id": def_id,
                "rw_classification": item["rw_classification"],
                "side_effect_class": item["side_effect_class"],
                "risk_level": item["risk_level"],
                "autonomy_eligibility": item["autonomy_eligibility"],
                "scope_support": item["scope_support"],
                "idempotency_mode": item["idempotency_mode"],
                "verification_mode": item["verification_mode"],
                "req_perms": req_perms_str,
                "input_schema": input_schema_str,
                "output_schema": output_schema_str,
                "timeout_policy": timeout_str,
                "approval_reqs": approval_str,
                "audit_meta": audit_str,
                "schema_hash": schema_hash,
                "spec_hash": spec_hash,
            },
        )
        conn.execute(
            sa.text(
                """
                UPDATE public.capability_definitions
                SET active_version_id = :ver_id
                WHERE id = :def_id AND active_version_id IS NULL;
                """
            ),
            {"ver_id": ver_id, "def_id": def_id},
        )
        conn.execute(
            sa.text(
                """
                INSERT INTO public.capability_health (
                    id, capability_definition_id, organization_id, store_id,
                    health_status, consecutive_failures
                ) VALUES (
                    :health_id, :def_id, NULL, NULL, 'healthy', 0
                )
                ON CONFLICT DO NOTHING;
                """
            ),
            {"health_id": health_id, "def_id": def_id},
        )


def downgrade() -> None:
    _drop_rls("policy_evaluation_logs")
    _drop_rls("policy_definitions")
    _drop_rls("capability_health")
    _drop_rls("capability_versions")
    _drop_rls("capability_definitions")

    op.drop_column("h_approval_requests", "policy_evaluation_id")
    op.drop_column("h_approval_requests", "canonical_arguments_hash")
    op.drop_column("h_approval_requests", "capability_version_id")
    op.drop_column("h_approval_requests", "capability_definition_id")

    op.drop_column("action_proposals", "policy_evaluation_id")
    op.drop_column("action_proposals", "capability_version_id")

    op.execute(
        "DROP TRIGGER IF EXISTS trg_policy_eval_logs_append_only ON public.policy_evaluation_logs;"
    )
    op.execute("DROP FUNCTION IF EXISTS public.prevent_policy_eval_log_mutation();")
    op.drop_index("ix_policy_eval_logs_org_time", table_name="policy_evaluation_logs")
    op.drop_table("policy_evaluation_logs")

    op.execute("DROP INDEX IF EXISTS public.uq_policy_defs_scope_key_ver;")
    op.drop_table("policy_definitions")

    op.execute(
        "DROP TRIGGER IF EXISTS trg_cap_health_parent_scope ON public.capability_health;"
    )
    op.execute("DROP FUNCTION IF EXISTS public.enforce_capability_health_parent_scope();")
    op.execute("DROP INDEX IF EXISTS public.uq_cap_health_def_scope;")
    op.drop_table("capability_health")

    op.execute(
        "DROP TRIGGER IF EXISTS trg_cap_versions_immutable ON public.capability_versions;"
    )
    op.execute(
        "DROP FUNCTION IF EXISTS public.prevent_published_capability_version_mutation();"
    )
    op.execute(
        "ALTER TABLE public.capability_definitions "
        "DROP CONSTRAINT IF EXISTS fk_cap_defs_active_version_same_def;"
    )
    op.drop_index("ix_cap_vers_def_status", table_name="capability_versions")
    op.drop_table("capability_versions")

    op.drop_index("ix_cap_defs_planner_lookup", table_name="capability_definitions")
    op.execute("DROP INDEX IF EXISTS public.uq_cap_defs_scope_key;")
    op.drop_table("capability_definitions")

    op.execute(
        "DROP TRIGGER IF EXISTS trg_mcp_servers_immutable_slug ON public.mcp_servers;"
    )
    op.execute("DROP FUNCTION IF EXISTS public.prevent_mcp_server_slug_mutation();")
    op.execute("DROP INDEX IF EXISTS public.uq_mcp_servers_org_store_slug_active;")
    op.drop_constraint("ck_mcp_servers_tenant_context_mode", "mcp_servers", type_="check")
    op.drop_column("mcp_servers", "tenant_context_mode")
    op.drop_column("mcp_servers", "server_slug")


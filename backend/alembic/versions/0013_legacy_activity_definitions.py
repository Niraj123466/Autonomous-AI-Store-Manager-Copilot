"""Create activity_definitions/activity_versions and seed 10 legacy MON/AUT activities.

Revision ID: 0013_legacy_activity_definitions
Revises: 0012_analytics_isolation
Create Date: 2026-12-20 16:55:00.000000
"""

import hashlib
import json
import uuid
from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0013_legacy_activity_definitions"
down_revision: str | Sequence[str] | None = "0012_analytics_isolation"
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

_LEGACY_ACTIVITIES: tuple[dict[str, Any], ...] = (
    {
        "activity_code": "MON-01",
        "legacy_code": "MON-01",
        "name": "Daily Sales Shortfall Monitoring",
        "description": (
            "Compares store daily or intraday prorated sales against sales_targets and flags "
            "significant shortfalls."
        ),
        "department": "sales_revenue",
        "activity_kind": "monitoring",
        "autonomy_tier": "read_only",
        "spec_json": {
            "legacy_evaluator": "evaluate_mon_01",
            "classification": "M",
            "persists_to_monitoring_findings": True,
            "supports_intraday_proration": True,
            "policy_key": "monitoring.sales_shortfall",
        },
    },
    {
        "activity_code": "MON-05",
        "legacy_code": "MON-05",
        "name": "Stock Levels & Out-of-Stock Monitoring",
        "description": (
            "Evaluates SKU inventory balances across warehouses against reorder_level and flags "
            "out-of-stock, below-reorder, and shelf-empty conditions."
        ),
        "department": "inventory",
        "activity_kind": "monitoring",
        "autonomy_tier": "read_only",
        "spec_json": {
            "legacy_evaluator": "evaluate_mon_05",
            "classification": "M",
            "persists_to_monitoring_findings": True,
            "policy_key": "monitoring.stock_levels",
        },
    },
    {
        "activity_code": "MON-07",
        "legacy_code": "MON-07",
        "name": "Supply & Purchase Order Risk Monitoring",
        "description": (
            "Detects overdue purchase orders and low-stock supply chain risks across active "
            "deliveries."
        ),
        "department": "procurement_suppliers",
        "activity_kind": "monitoring",
        "autonomy_tier": "read_only",
        "spec_json": {
            "legacy_evaluator": "evaluate_mon_07",
            "classification": "M",
            "persists_to_monitoring_findings": True,
            "policy_key": "monitoring.supply_risk",
        },
    },
    {
        "activity_code": "MON-09",
        "legacy_code": "MON-09",
        "name": "Employee Shift Coverage Monitoring",
        "description": (
            "Evaluates scheduled employee shifts against shift_coverage_requirements across "
            "lookahead days."
        ),
        "department": "employee_hr",
        "activity_kind": "monitoring",
        "autonomy_tier": "read_only",
        "spec_json": {
            "legacy_evaluator": "evaluate_mon_09",
            "classification": "M",
            "persists_to_monitoring_findings": True,
            "policy_key": "monitoring.shift_coverage",
        },
    },
    {
        "activity_code": "MON-10",
        "legacy_code": "MON-10",
        "name": "Operational Issue Prioritization",
        "description": (
            "Deterministically ranks open monitoring findings, overdue tasks, and service tickets "
            "by urgency and business impact."
        ),
        "department": "risk_anomaly",
        "activity_kind": "monitoring",
        "autonomy_tier": "read_only",
        "spec_json": {
            "legacy_evaluator": "rank_unresolved_issues",
            "classification": "M",
            "persists_to_monitoring_findings": False,
            "policy_key": "monitoring.prioritization",
        },
    },
    {
        "activity_code": "AUT-11",
        "legacy_code": "AUT-11",
        "name": "Autonomous Shelf Replenishment",
        "description": (
            "Class A two-phase shelf replenishment: creates an operational task and replenishes "
            "shelf stock from backroom inventory upon task completion."
        ),
        "department": "inventory",
        "activity_kind": "autonomous",
        "autonomy_tier": "auto_execute",
        "spec_json": {
            "legacy_rule": "compute_aut_11_replenishment",
            "classification": "A",
            "requires_h_approval": False,
            "two_phase_task_completion": True,
            "capabilities": ["desk.create_task", "wms.replenish_shelf"],
            "policy_key": "autonomous.replenishment",
        },
    },
    {
        "activity_code": "AUT-13",
        "legacy_code": "AUT-13",
        "name": "Inter-Warehouse Stock Transfer",
        "description": (
            "Class H inter-warehouse stock transfer: evaluated before AUT-12; creates transfer "
            "request and H-approval before executing transfer_stock."
        ),
        "department": "warehouse_supply_chain",
        "activity_kind": "autonomous",
        "autonomy_tier": "h_approval_required",
        "spec_json": {
            "legacy_rule": "compute_aut_13_transfer",
            "classification": "H",
            "requires_h_approval": True,
            "precedence_rank": 1,
            "supersedes": ["AUT-12"],
            "mutex_scope_prefix": "shortage:sku:",
            "capabilities": [
                "wms.create_transfer_request",
                "h_approval.request",
                "wms.transfer_stock",
            ],
            "policy_key": "autonomous.transfer",
        },
    },
    {
        "activity_code": "AUT-12",
        "legacy_code": "AUT-12",
        "name": "Supplier Purchase Requisition & Order",
        "description": (
            "Class H supplier procurement: deferred when AUT-13 is active for the same SKU; "
            "creates purchase requisition and H-approval before creating purchase order."
        ),
        "department": "procurement_suppliers",
        "activity_kind": "autonomous",
        "autonomy_tier": "h_approval_required",
        "spec_json": {
            "legacy_rule": "compute_aut_12_purchase",
            "classification": "H",
            "requires_h_approval": True,
            "precedence_rank": 2,
            "deferred_when_active": ["AUT-13"],
            "mutex_scope_prefix": "shortage:sku:",
            "capabilities": [
                "erp.create_purchase_requisition",
                "h_approval.request",
                "erp.create_purchase_order",
            ],
            "policy_key": "autonomous.purchasing",
        },
    },
    {
        "activity_code": "AUT-22",
        "legacy_code": "AUT-22",
        "name": "Customer Complaint Ticket Creation",
        "description": (
            "Class A complaint intake: classifies unprocessed customer complaints and creates "
            "service tickets with SLA due dates."
        ),
        "department": "store_operations",
        "activity_kind": "autonomous",
        "autonomy_tier": "auto_execute",
        "spec_json": {
            "legacy_rule": "compute_aut_22_ticket",
            "classification": "A",
            "requires_h_approval": False,
            "capabilities": ["desk.create_service_ticket"],
            "policy_key": "autonomous.complaints",
        },
    },
    {
        "activity_code": "AUT-30",
        "legacy_code": "AUT-30",
        "name": "Overdue Task Reminder & Escalation",
        "description": (
            "Class A overdue task follow-up: sends reminders to assigned employees or escalates "
            "overdue operational tasks to store managers."
        ),
        "department": "store_operations",
        "activity_kind": "autonomous",
        "autonomy_tier": "auto_execute",
        "spec_json": {
            "legacy_rule": "compute_aut_30_action",
            "classification": "A",
            "requires_h_approval": False,
            "capabilities": ["desk.send_notification"],
            "policy_key": "autonomous.overdue_tasks",
        },
    },
)


def _deterministic_ids(activity_code: str) -> tuple[uuid.UUID, uuid.UUID]:
    def_id = uuid.uuid5(uuid.NAMESPACE_URL, f"autonomous-store-manager/activity/{activity_code}")
    ver_id = uuid.uuid5(
        uuid.NAMESPACE_URL, f"autonomous-store-manager/activity/{activity_code}/v1"
    )
    return def_id, ver_id


def _apply_rls(table: str) -> None:
    op.execute(
        f"""
        CREATE POLICY rls_activity_select ON public.{table}
        FOR SELECT
        USING (
            security_ctx.current_org_id() IS NOT NULL
            AND (
                (organization_id IS NULL AND store_id IS NULL)
                OR (
                    organization_id = security_ctx.current_org_id()
                    AND (
                        store_id IS NULL
                        OR security_ctx.current_scope_mode() = 'org_wide'
                        OR store_id = security_ctx.current_store_id()
                    )
                )
            )
        );
        CREATE POLICY rls_activity_insert ON public.{table}
        FOR INSERT
        WITH CHECK (
            organization_id IS NOT NULL
            AND organization_id = security_ctx.current_org_id()
            AND (
                (
                    security_ctx.current_role() = 'Administrator'
                    AND (
                        store_id IS NULL
                        OR security_ctx.current_scope_mode() = 'org_wide'
                        OR store_id = security_ctx.current_store_id()
                    )
                )
                OR (
                    security_ctx.current_role() = 'Manager'
                    AND store_id IS NOT NULL
                    AND store_id = security_ctx.current_store_id()
                )
            )
        );
        CREATE POLICY rls_activity_update ON public.{table}
        FOR UPDATE
        USING (
            organization_id IS NOT NULL
            AND organization_id = security_ctx.current_org_id()
            AND (
                (
                    security_ctx.current_role() = 'Administrator'
                    AND (
                        store_id IS NULL
                        OR security_ctx.current_scope_mode() = 'org_wide'
                        OR store_id = security_ctx.current_store_id()
                    )
                )
                OR (
                    security_ctx.current_role() = 'Manager'
                    AND store_id IS NOT NULL
                    AND store_id = security_ctx.current_store_id()
                )
            )
        )
        WITH CHECK (
            organization_id IS NOT NULL
            AND organization_id = security_ctx.current_org_id()
            AND (
                (
                    security_ctx.current_role() = 'Administrator'
                    AND (
                        store_id IS NULL
                        OR security_ctx.current_scope_mode() = 'org_wide'
                        OR store_id = security_ctx.current_store_id()
                    )
                )
                OR (
                    security_ctx.current_role() = 'Manager'
                    AND store_id IS NOT NULL
                    AND store_id = security_ctx.current_store_id()
                )
            )
        );
        CREATE POLICY rls_activity_delete ON public.{table}
        FOR DELETE
        USING (
            organization_id IS NOT NULL
            AND organization_id = security_ctx.current_org_id()
            AND (
                (
                    security_ctx.current_role() = 'Administrator'
                    AND (
                        store_id IS NULL
                        OR security_ctx.current_scope_mode() = 'org_wide'
                        OR store_id = security_ctx.current_store_id()
                    )
                )
                OR (
                    security_ctx.current_role() = 'Manager'
                    AND store_id IS NOT NULL
                    AND store_id = security_ctx.current_store_id()
                )
            )
        );
        """
    )
    op.execute(f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY;")
    op.execute(f"ALTER TABLE public.{table} FORCE ROW LEVEL SECURITY;")


def _drop_rls(table: str) -> None:
    op.execute(f"DROP POLICY IF EXISTS rls_activity_select ON public.{table};")
    op.execute(f"DROP POLICY IF EXISTS rls_activity_insert ON public.{table};")
    op.execute(f"DROP POLICY IF EXISTS rls_activity_update ON public.{table};")
    op.execute(f"DROP POLICY IF EXISTS rls_activity_delete ON public.{table};")
    op.execute(f"ALTER TABLE public.{table} NO FORCE ROW LEVEL SECURITY;")
    op.execute(f"ALTER TABLE public.{table} DISABLE ROW LEVEL SECURITY;")


def upgrade() -> None:
    op.create_table(
        "activity_definitions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "organization_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("activity_code", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("department", sa.String(length=64), nullable=False),
        sa.Column("activity_kind", sa.String(length=24), nullable=False),
        sa.Column("creation_source", sa.String(length=24), nullable=False),
        sa.Column(
            "status", sa.String(length=24), nullable=False, server_default=sa.text("'draft'")
        ),
        sa.Column("active_version_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("legacy_code", sa.String(length=16), nullable=True),
        sa.Column(
            "created_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "updated_by_user_id",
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
            name="ck_activity_defs_global_null_store",
        ),
        sa.CheckConstraint(_DEPARTMENT_CHECK, name="ck_activity_defs_department"),
        sa.CheckConstraint(
            "activity_kind IN ('monitoring', 'autonomous', 'reporting', 'hybrid')",
            name="ck_activity_defs_kind",
        ),
        sa.CheckConstraint(
            "creation_source IN ('system_seed', 'visual_builder', 'natural_language', 'api')",
            name="ck_activity_defs_source",
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'published', 'disabled', 'archived')",
            name="ck_activity_defs_status",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "store_id"],
            ["stores.organization_id", "stores.id"],
            ondelete="RESTRICT",
            name="fk_activity_defs_org_store",
        ),
        sa.UniqueConstraint(
            "id", "organization_id", "store_id", name="uq_activity_defs_id_org_store"
        ),
    )
    op.execute(
        f"""
        CREATE UNIQUE INDEX uq_activity_defs_scope_code
        ON public.activity_definitions (
            COALESCE(organization_id, '{_ZERO_UUID}'::uuid),
            COALESCE(store_id, '{_ZERO_UUID}'::uuid),
            activity_code
        )
        WHERE status != 'archived';
        """
    )
    op.create_index(
        "ix_activity_defs_org_store_status",
        "activity_definitions",
        ["organization_id", "store_id", "status", "department"],
    )

    op.create_table(
        "activity_versions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "organization_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "activity_definition_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("activity_definitions.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column(
            "version_status",
            sa.String(length=24),
            nullable=False,
            server_default=sa.text("'draft'"),
        ),
        sa.Column(
            "schema_version", sa.Integer(), nullable=False, server_default=sa.text("1")
        ),
        sa.Column("autonomy_tier", sa.String(length=24), nullable=False),
        sa.Column(
            "spec_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("spec_hash", sa.String(length=64), nullable=False),
        sa.Column("change_summary", sa.Text(), nullable=True),
        sa.Column(
            "published_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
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
            name="ck_activity_vers_global_null_store",
        ),
        sa.CheckConstraint("version_number >= 1", name="ck_activity_vers_number_pos"),
        sa.CheckConstraint(
            "version_status IN ('draft', 'published')",
            name="ck_activity_vers_status",
        ),
        sa.CheckConstraint(
            "autonomy_tier IN ('read_only', 'auto_execute', 'confirm_required', "
            "'h_approval_required')",
            name="ck_activity_vers_autonomy_tier",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "store_id"],
            ["stores.organization_id", "stores.id"],
            ondelete="RESTRICT",
            name="fk_activity_vers_org_store",
        ),
        sa.UniqueConstraint(
            "activity_definition_id", "version_number", name="uq_activity_versions_def_num"
        ),
    )
    op.create_index(
        "ix_activity_versions_def_status",
        "activity_versions",
        ["activity_definition_id", "version_status"],
    )

    op.execute(
        """
        ALTER TABLE public.activity_definitions
        ADD CONSTRAINT fk_activity_defs_active_version
        FOREIGN KEY (active_version_id)
        REFERENCES public.activity_versions(id)
        ON DELETE SET NULL
        DEFERRABLE INITIALLY DEFERRED;
        """
    )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.prevent_published_version_mutation()
        RETURNS TRIGGER
        LANGUAGE plpgsql
        SET search_path = pg_catalog, public
        AS $$
        BEGIN
            IF OLD.version_status = 'published' THEN
                RAISE EXCEPTION 'Published activity versions are immutable';
            END IF;
            IF TG_OP = 'DELETE' THEN
                RETURN OLD;
            END IF;
            RETURN NEW;
        END;
        $$;

        CREATE TRIGGER trg_activity_versions_immutable
        BEFORE UPDATE OR DELETE ON public.activity_versions
        FOR EACH ROW
        EXECUTE FUNCTION public.prevent_published_version_mutation();

        CREATE OR REPLACE FUNCTION public.enforce_activity_version_scope()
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
            FROM public.activity_definitions
            WHERE id = NEW.activity_definition_id;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'Parent activity_definition not found';
            END IF;

            IF NEW.organization_id IS DISTINCT FROM v_def_org
               OR NEW.store_id IS DISTINCT FROM v_def_store THEN
                RAISE EXCEPTION 'activity_versions scope must match parent activity_definition';
            END IF;

            RETURN NEW;
        END;
        $$;

        CREATE TRIGGER trg_activity_versions_scope
        BEFORE INSERT OR UPDATE ON public.activity_versions
        FOR EACH ROW
        EXECUTE FUNCTION public.enforce_activity_version_scope();
        """
    )

    # Grants & least privilege
    op.execute(
        "GRANT SELECT, INSERT, UPDATE, DELETE ON public.activity_definitions TO app_runtime;"
    )
    op.execute("GRANT SELECT, INSERT, UPDATE ON public.activity_versions TO app_runtime;")
    op.execute("REVOKE DELETE ON public.activity_versions FROM app_runtime;")
    op.execute(
        "REVOKE ALL ON public.activity_definitions, public.activity_versions "
        "FROM analytics_readonly;"
    )

    # FORCE RLS policies
    _apply_rls("activity_definitions")
    _apply_rls("activity_versions")

    # Idempotent seed of the 10 verified legacy MON/AUT global templates
    seed_legacy_activities(op.get_bind())


def seed_legacy_activities(conn: sa.Connection) -> None:
    """Idempotently seed the 10 verified legacy MON/AUT global templates."""
    for item in _LEGACY_ACTIVITIES:
        def_id, ver_id = _deterministic_ids(item["activity_code"])
        spec_canonical = json.dumps(item["spec_json"], sort_keys=True, separators=(",", ":"))
        spec_hash = hashlib.sha256(spec_canonical.encode("utf-8")).hexdigest()

        conn.execute(
            sa.text(
                """
                INSERT INTO public.activity_definitions (
                    id, organization_id, store_id, activity_code, name, description,
                    department, activity_kind, creation_source, status, active_version_id,
                    legacy_code
                ) VALUES (
                    :id, NULL, NULL, :activity_code, :name, :description,
                    :department, :activity_kind, 'system_seed', 'published', NULL,
                    :legacy_code
                )
                ON CONFLICT DO NOTHING;
                """
            ),
            {
                "id": def_id,
                "activity_code": item["activity_code"],
                "name": item["name"],
                "description": item["description"],
                "department": item["department"],
                "activity_kind": item["activity_kind"],
                "legacy_code": item["legacy_code"],
            },
        )
        conn.execute(
            sa.text(
                """
                INSERT INTO public.activity_versions (
                    id, organization_id, store_id, activity_definition_id,
                    version_number, version_status, schema_version, autonomy_tier,
                    spec_json, spec_hash, change_summary, published_at
                ) VALUES (
                    :ver_id, NULL, NULL, :def_id,
                    1, 'published', 1, :autonomy_tier,
                    CAST(:spec_json AS jsonb), :spec_hash,
                    'Initial system_seed legacy compatibility v1', now()
                )
                ON CONFLICT DO NOTHING;
                """
            ),
            {
                "ver_id": ver_id,
                "def_id": def_id,
                "autonomy_tier": item["autonomy_tier"],
                "spec_json": spec_canonical,
                "spec_hash": spec_hash,
            },
        )
        conn.execute(
            sa.text(
                """
                UPDATE public.activity_definitions
                SET active_version_id = :ver_id
                WHERE id = :def_id AND active_version_id IS NULL;
                """
            ),
            {"ver_id": ver_id, "def_id": def_id},
        )


def downgrade() -> None:
    _drop_rls("activity_versions")
    _drop_rls("activity_definitions")

    op.execute(
        "DROP TRIGGER IF EXISTS trg_activity_versions_scope ON public.activity_versions;"
    )
    op.execute("DROP FUNCTION IF EXISTS public.enforce_activity_version_scope();")
    op.execute(
        "DROP TRIGGER IF EXISTS trg_activity_versions_immutable ON public.activity_versions;"
    )
    op.execute("DROP FUNCTION IF EXISTS public.prevent_published_version_mutation();")

    op.execute(
        "ALTER TABLE public.activity_definitions "
        "DROP CONSTRAINT IF EXISTS fk_activity_defs_active_version;"
    )
    op.drop_index("ix_activity_versions_def_status", table_name="activity_versions")
    op.drop_table("activity_versions")
    op.drop_index("ix_activity_defs_org_store_status", table_name="activity_definitions")
    op.execute("DROP INDEX IF EXISTS public.uq_activity_defs_scope_code;")
    op.drop_table("activity_definitions")

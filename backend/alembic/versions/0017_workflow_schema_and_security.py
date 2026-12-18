"""Create workflow engine tables, RLS policies, and worker security_ctx functions (Phase 3 C.2).

Revision ID: 0017_workflow_schema_and_security
Revises: 0016_h_approval_invalidated
Create Date: 2026-12-20 19:05:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0017_workflow_schema_security"
down_revision: str | Sequence[str] | None = "0016_h_approval_invalidated"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ZERO_UUID = "00000000-0000-0000-0000-000000000000"


def _apply_scope_rls(table: str, *, allow_global_select: bool) -> None:
    """Apply standard org/store FORCE ROW LEVEL SECURITY policies."""
    if allow_global_select:
        select_expr = (
            "organization_id IS NULL OR ("
            "organization_id = security_ctx.current_org_id() "
            "AND (security_ctx.current_scope_mode() = 'org_wide' "
            "OR store_id IS NULL OR store_id = security_ctx.current_store_id())"
            ")"
        )
    else:
        select_expr = (
            "organization_id = security_ctx.current_org_id() "
            "AND (security_ctx.current_scope_mode() = 'org_wide' "
            "OR store_id IS NULL OR store_id = security_ctx.current_store_id())"
        )

    write_expr = (
        "organization_id IS NOT NULL "
        "AND organization_id = security_ctx.current_org_id() "
        "AND (security_ctx.current_scope_mode() = 'org_wide' "
        "OR store_id = security_ctx.current_store_id())"
    )
    op.execute(
        f"""
        CREATE POLICY rls_tenant_select ON public.{table}
        FOR SELECT
        USING ({select_expr});

        CREATE POLICY rls_tenant_insert ON public.{table}
        FOR INSERT
        WITH CHECK ({write_expr});

        CREATE POLICY rls_tenant_update ON public.{table}
        FOR UPDATE
        USING ({write_expr})
        WITH CHECK ({write_expr});

        CREATE POLICY rls_tenant_delete ON public.{table}
        FOR DELETE
        USING ({write_expr});

        ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY;
        ALTER TABLE public.{table} FORCE ROW LEVEL SECURITY;
        """
    )


def _drop_rls(table: str) -> None:
    op.execute(f"DROP POLICY IF EXISTS rls_tenant_select ON public.{table};")
    op.execute(f"DROP POLICY IF EXISTS rls_tenant_insert ON public.{table};")
    op.execute(f"DROP POLICY IF EXISTS rls_tenant_update ON public.{table};")
    op.execute(f"DROP POLICY IF EXISTS rls_tenant_delete ON public.{table};")
    op.execute(f"ALTER TABLE public.{table} NO FORCE ROW LEVEL SECURITY;")
    op.execute(f"ALTER TABLE public.{table} DISABLE ROW LEVEL SECURITY;")


def upgrade() -> None:
    # 1. workflow_definitions
    op.create_table(
        "workflow_definitions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "organization_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("workflow_key", sa.String(length=64), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column(
            "activity_version_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("activity_versions.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column(
            "status",
            sa.String(length=24),
            nullable=False,
            server_default=sa.text("'draft'"),
        ),
        sa.Column(
            "schema_version",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("1"),
        ),
        sa.Column(
            "steps_spec_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "retry_policy_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "max_parallel_steps",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("4"),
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
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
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
            name="ck_workflow_defs_global_null_store",
        ),
        sa.CheckConstraint("version_number >= 1", name="ck_workflow_defs_version_pos"),
        sa.CheckConstraint("schema_version >= 1", name="ck_workflow_defs_schema_ver_pos"),
        sa.CheckConstraint(
            "max_parallel_steps >= 1 AND max_parallel_steps <= 16",
            name="ck_workflow_defs_max_parallel",
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'published', 'disabled', 'archived')",
            name="ck_workflow_defs_status",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "store_id"],
            ["stores.organization_id", "stores.id"],
            ondelete="RESTRICT",
            name="fk_workflow_defs_org_store",
        ),
    )
    op.execute(
        f"""
        CREATE UNIQUE INDEX uq_workflow_defs_scope_key_ver
        ON public.workflow_definitions (
            COALESCE(organization_id, '{_ZERO_UUID}'::uuid),
            COALESCE(store_id, '{_ZERO_UUID}'::uuid),
            workflow_key,
            version_number
        );
        """
    )
    op.create_index(
        "ix_workflow_defs_activity_ver",
        "workflow_definitions",
        ["activity_version_id"],
    )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.enforce_workflow_definition_immutability()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF OLD.status != 'draft' THEN
                IF TG_OP = 'DELETE' THEN
                    RAISE EXCEPTION
                        'Published, disabled, or archived workflow_definitions '
                        'cannot be deleted.';
                END IF;
                IF NEW.organization_id IS DISTINCT FROM OLD.organization_id
                   OR NEW.store_id IS DISTINCT FROM OLD.store_id
                   OR NEW.workflow_key IS DISTINCT FROM OLD.workflow_key
                   OR NEW.version_number IS DISTINCT FROM OLD.version_number
                   OR NEW.activity_version_id IS DISTINCT FROM OLD.activity_version_id
                   OR NEW.schema_version IS DISTINCT FROM OLD.schema_version
                   OR NEW.steps_spec_json IS DISTINCT FROM OLD.steps_spec_json
                   OR NEW.retry_policy_json IS DISTINCT FROM OLD.retry_policy_json
                   OR NEW.max_parallel_steps IS DISTINCT FROM OLD.max_parallel_steps
                   OR NEW.spec_hash IS DISTINCT FROM OLD.spec_hash
                   OR NEW.published_by_user_id IS DISTINCT FROM OLD.published_by_user_id
                   OR NEW.published_at IS DISTINCT FROM OLD.published_at
                   OR NEW.status = 'draft'
                THEN
                    RAISE EXCEPTION
                        'Published workflow_definitions content is immutable; '
                        'only status transitions (published -> disabled | archived) are permitted.';
                END IF;
            END IF;
            RETURN NEW;
        END;
        $$;

        CREATE TRIGGER trg_workflow_defs_immutable_published
        BEFORE UPDATE OR DELETE ON public.workflow_definitions
        FOR EACH ROW
        EXECUTE FUNCTION public.enforce_workflow_definition_immutability();
        """
    )

    # 2. workflow_triggers
    op.create_table(
        "workflow_triggers",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "organization_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "activity_definition_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("activity_definitions.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "workflow_definition_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workflow_definitions.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column("trigger_type", sa.String(length=24), nullable=False),
        sa.Column(
            "is_enabled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
        sa.Column("schedule_cron", sa.String(length=64), nullable=True),
        sa.Column(
            "schedule_clock_mode",
            sa.String(length=16),
            nullable=False,
            server_default=sa.text("'simulated'"),
        ),
        sa.Column("event_type", sa.String(length=64), nullable=True),
        sa.Column(
            "event_filter_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "default_input_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "cooldown_seconds",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("300"),
        ),
        sa.Column("last_fired_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("next_fire_at", sa.DateTime(timezone=True), nullable=True),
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
            "trigger_type IN ('manual', 'schedule', 'business_event')",
            name="ck_wf_triggers_type",
        ),
        sa.CheckConstraint(
            "schedule_clock_mode IN ('simulated', 'wall_utc')",
            name="ck_wf_triggers_clock_mode",
        ),
        sa.CheckConstraint("cooldown_seconds >= 0", name="ck_wf_triggers_cooldown_non_neg"),
        sa.CheckConstraint(
            "trigger_type != 'schedule' OR schedule_cron IS NOT NULL",
            name="ck_wf_triggers_schedule_requires_cron",
        ),
        sa.CheckConstraint(
            "trigger_type != 'business_event' OR event_type IS NOT NULL",
            name="ck_wf_triggers_event_requires_type",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "store_id"],
            ["stores.organization_id", "stores.id"],
            ondelete="RESTRICT",
            name="fk_wf_triggers_org_store",
        ),
    )
    op.create_index(
        "ix_wf_triggers_due_schedule",
        "workflow_triggers",
        ["is_enabled", "trigger_type", "next_fire_at"],
        postgresql_where=sa.text("is_enabled = true AND trigger_type = 'schedule'"),
    )
    op.create_index(
        "ix_wf_triggers_event_lookup",
        "workflow_triggers",
        ["organization_id", "event_type", "is_enabled"],
        postgresql_where=sa.text("is_enabled = true AND trigger_type = 'business_event'"),
    )

    # 3. workflow_executions
    op.create_table(
        "workflow_executions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "organization_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "activity_definition_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("activity_definitions.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column(
            "activity_version_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("activity_versions.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column(
            "workflow_definition_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workflow_definitions.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "workflow_trigger_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workflow_triggers.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("trigger_type", sa.String(length=24), nullable=False),
        sa.Column(
            "triggered_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("concurrency_key", sa.String(length=128), nullable=True),
        sa.Column(
            "status",
            sa.String(length=32),
            nullable=False,
            server_default=sa.text("'queued'"),
        ),
        sa.Column(
            "input_context_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "output_result_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("error_summary", sa.Text(), nullable=True),
        sa.Column("triggered_at_sim_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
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
            "trigger_type IN ('manual', 'schedule', 'business_event', 'copilot', 'event_replay')",
            name="ck_workflow_execs_trigger_type",
        ),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'awaiting_approval', 'paused_blocked', "
            "'completed', 'failed', 'cancelled', 'reconciliation_required')",
            name="ck_workflow_execs_status",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "store_id"],
            ["stores.organization_id", "stores.id"],
            ondelete="RESTRICT",
            name="fk_workflow_execs_org_store",
        ),
        sa.UniqueConstraint(
            "organization_id",
            "store_id",
            "idempotency_key",
            name="uq_workflow_execs_tenant_idem",
        ),
        sa.UniqueConstraint(
            "id",
            "organization_id",
            "store_id",
            name="uq_workflow_execs_id_org_store",
        ),
    )
    op.create_index(
        "uq_workflow_execs_active_concurrency",
        "workflow_executions",
        ["organization_id", "store_id", "concurrency_key"],
        unique=True,
        postgresql_where=sa.text(
            "concurrency_key IS NOT NULL "
            "AND status IN ('queued', 'running', 'awaiting_approval', 'paused_blocked')"
        ),
    )
    op.create_index(
        "ix_workflow_execs_store_status",
        "workflow_executions",
        ["organization_id", "store_id", "status", "created_at"],
    )

    # 4. workflow_execution_steps
    op.create_table(
        "workflow_execution_steps",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "organization_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("workflow_execution_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("step_key", sa.String(length=64), nullable=False),
        sa.Column("step_type", sa.String(length=24), nullable=False),
        sa.Column("capability_key", sa.String(length=160), nullable=True),
        sa.Column(
            "capability_version_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("capability_versions.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column(
            "policy_evaluation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("policy_evaluation_logs.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "h_approval_request_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("h_approval_requests.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column(
            "status",
            sa.String(length=32),
            nullable=False,
            server_default=sa.text("'pending'"),
        ),
        sa.Column(
            "attempt_count",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "max_retries",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column("next_retry_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("lease_owner", sa.String(length=128), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column(
            "step_spec_snapshot_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "input_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "output_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column(
            "verification_evidence_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("error_summary", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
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
            "step_type IN ('capability', 'condition')",
            name="ck_wf_exec_steps_type",
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'queued', 'running', 'awaiting_approval', "
            "'completed', 'skipped', 'failed', 'reconciliation_required', 'cancelled')",
            name="ck_wf_exec_steps_status",
        ),
        sa.CheckConstraint("attempt_count >= 0", name="ck_wf_exec_steps_attempt_non_neg"),
        sa.CheckConstraint("max_retries >= 0", name="ck_wf_exec_steps_max_retries_non_neg"),
        sa.ForeignKeyConstraint(
            ["organization_id", "store_id"],
            ["stores.organization_id", "stores.id"],
            ondelete="RESTRICT",
            name="fk_wf_exec_steps_org_store",
        ),
        sa.ForeignKeyConstraint(
            ["workflow_execution_id", "organization_id", "store_id"],
            [
                "workflow_executions.id",
                "workflow_executions.organization_id",
                "workflow_executions.store_id",
            ],
            ondelete="CASCADE",
            name="fk_wf_exec_steps_parent_scope",
        ),
        sa.UniqueConstraint(
            "workflow_execution_id",
            "step_key",
            name="uq_wf_exec_steps_exec_key",
        ),
        sa.UniqueConstraint(
            "organization_id",
            "store_id",
            "idempotency_key",
            name="uq_wf_exec_steps_tenant_idem",
        ),
    )
    op.create_index(
        "ix_wf_exec_steps_claim",
        "workflow_execution_steps",
        ["status", "next_retry_at", "lease_expires_at", "created_at"],
        postgresql_where=sa.text("status IN ('queued', 'running')"),
    )
    op.create_index(
        "ix_wf_exec_steps_h_approval",
        "workflow_execution_steps",
        ["h_approval_request_id"],
        postgresql_where=sa.text("h_approval_request_id IS NOT NULL"),
    )

    # 5. generated_artifacts
    op.create_table(
        "generated_artifacts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "organization_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("artifact_type", sa.String(length=32), nullable=False),
        sa.Column("source_type", sa.String(length=32), nullable=False),
        sa.Column("source_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column(
            "artifact_payload_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "metadata_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "created_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "artifact_type IN ('sql_query_result', 'report', 'chart_spec', "
            "'activity_draft', 'export')",
            name="ck_generated_artifacts_type",
        ),
        sa.CheckConstraint(
            "source_type IN ('copilot_message', 'workflow_execution', "
            "'monitoring_run', 'manual')",
            name="ck_generated_artifacts_source_type",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "store_id"],
            ["stores.organization_id", "stores.id"],
            ondelete="RESTRICT",
            name="fk_generated_artifacts_org_store",
        ),
    )
    op.create_index(
        "ix_generated_artifacts_scope_source",
        "generated_artifacts",
        ["organization_id", "store_id", "source_type", "source_id"],
    )
    op.create_index(
        "ix_generated_artifacts_expires",
        "generated_artifacts",
        ["expires_at"],
        postgresql_where=sa.text("expires_at IS NOT NULL"),
    )

    # 6. Extend h_approval_requests with nullable workflow_execution_step_id
    op.add_column(
        "h_approval_requests",
        sa.Column(
            "workflow_execution_step_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workflow_execution_steps.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.create_index(
        "ix_h_approvals_wf_step",
        "h_approval_requests",
        ["workflow_execution_step_id"],
        postgresql_where=sa.text("workflow_execution_step_id IS NOT NULL"),
    )

    # 7. Grants & Least Privilege
    op.execute("GRANT SELECT, INSERT, UPDATE ON public.workflow_definitions TO app_runtime;")
    op.execute("REVOKE DELETE ON public.workflow_definitions FROM app_runtime;")
    op.execute(
        "GRANT SELECT, INSERT, UPDATE, DELETE ON public.workflow_triggers TO app_runtime;"
    )
    op.execute(
        "GRANT SELECT, INSERT, UPDATE, DELETE ON public.workflow_executions TO app_runtime;"
    )
    op.execute(
        "GRANT SELECT, INSERT, UPDATE, DELETE ON public.workflow_execution_steps TO app_runtime;"
    )
    op.execute(
        "GRANT SELECT, INSERT, UPDATE, DELETE ON public.generated_artifacts TO app_runtime;"
    )
    op.execute(
        "REVOKE ALL ON public.workflow_definitions, public.workflow_triggers, "
        "public.workflow_executions, public.workflow_execution_steps, "
        "public.generated_artifacts FROM analytics_readonly;"
    )

    # 8. FORCE ROW LEVEL SECURITY
    _apply_scope_rls("workflow_definitions", allow_global_select=True)
    _apply_scope_rls("workflow_triggers", allow_global_select=False)
    _apply_scope_rls("workflow_executions", allow_global_select=False)
    _apply_scope_rls("workflow_execution_steps", allow_global_select=False)
    _apply_scope_rls("generated_artifacts", allow_global_select=False)

    # 9. Worker security_ctx functions
    op.execute(
        """
        CREATE OR REPLACE FUNCTION security_ctx.set_context(
            p_organization_id uuid,
            p_store_id uuid,
            p_actor_role text,
            p_scope_mode text,
            p_actor_user_id uuid DEFAULT NULL,
            p_job_id uuid DEFAULT NULL
        )
        RETURNS void
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, security_ctx
        AS $$
        DECLARE
            v_pid integer := pg_backend_pid();
            v_txid xid8 := pg_current_xact_id();
            v_existing security_ctx.active_contexts%ROWTYPE;
            v_job_valid boolean := false;
        BEGIN
            IF p_organization_id IS NULL THEN
                RAISE EXCEPTION 'security_ctx: organization_id is required';
            END IF;
            IF p_scope_mode NOT IN ('store', 'org_wide') THEN
                RAISE EXCEPTION 'security_ctx: invalid scope_mode';
            END IF;
            IF p_actor_role NOT IN (
                'Administrator', 'Manager', 'system_worker', 'system_scheduler', 'system_sync'
            ) THEN
                RAISE EXCEPTION 'security_ctx: invalid actor_role';
            END IF;

            IF NOT EXISTS (
                SELECT 1 FROM public.organizations o WHERE o.id = p_organization_id
            ) THEN
                RAISE EXCEPTION 'security_ctx: unknown organization_id';
            END IF;

            IF p_store_id IS NOT NULL AND NOT EXISTS (
                SELECT 1 FROM public.stores s
                WHERE s.id = p_store_id
                  AND s.organization_id = p_organization_id
                  AND s.is_active = true
            ) THEN
                RAISE EXCEPTION
                    'security_ctx: store_id does not belong to organization_id or is inactive';
            END IF;

            IF p_actor_role = 'Manager' THEN
                IF p_scope_mode <> 'store' OR p_store_id IS NULL OR p_actor_user_id IS NULL THEN
                    RAISE EXCEPTION
                        'security_ctx: Manager requires store scope, store_id, and actor_user_id';
                END IF;
                IF NOT EXISTS (
                    SELECT 1 FROM public.users u
                    WHERE u.id = p_actor_user_id
                      AND u.organization_id = p_organization_id
                      AND u.store_id = p_store_id
                      AND u.role = 'Manager'
                      AND u.is_active = true
                ) THEN
                    RAISE EXCEPTION 'security_ctx: unauthorized Manager context';
                END IF;
            ELSIF p_actor_role = 'Administrator' THEN
                IF p_actor_user_id IS NULL THEN
                    RAISE EXCEPTION 'security_ctx: Administrator requires actor_user_id';
                END IF;
                IF p_scope_mode = 'org_wide' AND p_store_id IS NOT NULL THEN
                    RAISE EXCEPTION 'security_ctx: org_wide scope requires NULL store_id';
                END IF;
                IF p_scope_mode = 'store' AND p_store_id IS NULL THEN
                    RAISE EXCEPTION 'security_ctx: store scope requires non-NULL store_id';
                END IF;
                IF NOT EXISTS (
                    SELECT 1 FROM public.users u
                    WHERE u.id = p_actor_user_id
                      AND u.organization_id = p_organization_id
                      AND u.role = 'Administrator'
                      AND u.is_active = true
                ) THEN
                    RAISE EXCEPTION 'security_ctx: unauthorized Administrator context';
                END IF;
            ELSIF p_actor_role = 'system_worker' THEN
                IF p_scope_mode <> 'store'
                   OR p_store_id IS NULL
                   OR p_job_id IS NULL
                   OR p_actor_user_id IS NOT NULL THEN
                    RAISE EXCEPTION
                        'security_ctx: system_worker requires store, job_id, NULL user';
                END IF;
                SELECT (
                    EXISTS (
                        SELECT 1 FROM public.autonomous_execution_jobs j
                        WHERE j.id = p_job_id
                          AND j.organization_id = p_organization_id
                          AND j.store_id = p_store_id
                          AND j.status IN ('evaluating', 'executing', 'verifying')
                    )
                    OR EXISTS (
                        SELECT 1 FROM public.workflow_execution_steps ws
                        WHERE ws.id = p_job_id
                          AND ws.organization_id = p_organization_id
                          AND ws.store_id = p_store_id
                          AND ws.status = 'running'
                    )
                ) INTO v_job_valid;
                IF NOT v_job_valid THEN
                    RAISE EXCEPTION 'security_ctx: unauthorized system_worker job context';
                END IF;
            ELSIF p_actor_role = 'system_scheduler' THEN
                IF p_scope_mode <> 'store'
                   OR p_store_id IS NULL
                   OR p_actor_user_id IS NOT NULL
                   OR p_job_id IS NOT NULL THEN
                    RAISE EXCEPTION
                        'security_ctx: system_scheduler requires store, store_id, NULL user/job';
                END IF;
            ELSIF p_actor_role = 'system_sync' THEN
                IF p_actor_user_id IS NOT NULL OR p_job_id IS NOT NULL THEN
                    RAISE EXCEPTION
                        'security_ctx: system_sync requires NULL actor_user_id and NULL job_id';
                END IF;
                IF p_scope_mode = 'org_wide' AND p_store_id IS NOT NULL THEN
                    RAISE EXCEPTION 'security_ctx: org_wide sync requires NULL store_id';
                END IF;
                IF p_scope_mode = 'store' AND p_store_id IS NULL THEN
                    RAISE EXCEPTION 'security_ctx: store sync requires non-NULL store_id';
                END IF;
            END IF;

            SELECT * INTO v_existing
            FROM security_ctx.active_contexts ac
            WHERE ac.backend_pid = v_pid AND ac.txid = v_txid;

            IF FOUND THEN
                IF v_existing.organization_id IS DISTINCT FROM p_organization_id
                   OR v_existing.store_id IS DISTINCT FROM p_store_id
                   OR v_existing.actor_role IS DISTINCT FROM p_actor_role
                   OR v_existing.scope_mode IS DISTINCT FROM p_scope_mode
                   OR v_existing.actor_user_id IS DISTINCT FROM p_actor_user_id
                   OR v_existing.job_id IS DISTINCT FROM p_job_id THEN
                    RAISE EXCEPTION
                        'security_ctx: context is immutable within a transaction';
                END IF;
                RETURN;
            END IF;

            INSERT INTO security_ctx.active_contexts (
                backend_pid, txid, organization_id, store_id,
                actor_role, scope_mode, actor_user_id, job_id
            ) VALUES (
                v_pid, v_txid, p_organization_id, p_store_id,
                p_actor_role, p_scope_mode, p_actor_user_id, p_job_id
            );
        END;
        $$;

        CREATE OR REPLACE FUNCTION security_ctx.worker_claim_next_workflow_step(
            p_worker_id text,
            p_lease_seconds integer DEFAULT 120,
            p_now timestamptz DEFAULT now()
        )
        RETURNS TABLE (
            step_id uuid,
            workflow_execution_id uuid,
            organization_id uuid,
            store_id uuid
        )
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, security_ctx
        AS $$
        DECLARE
            v_step public.workflow_execution_steps%ROWTYPE;
            v_state_status text;
            v_ts timestamptz := COALESCE(p_now, now());
            v_lease integer := GREATEST(10, LEAST(COALESCE(p_lease_seconds, 120), 3600));
        BEGIN
            IF p_worker_id IS NULL OR length(trim(p_worker_id)) = 0 THEN
                RAISE EXCEPTION 'security_ctx: worker_id is required';
            END IF;

            SELECT s.* INTO v_step
            FROM public.workflow_execution_steps s
            JOIN public.workflow_executions e ON e.id = s.workflow_execution_id
            JOIN public.workflow_definitions wd ON wd.id = e.workflow_definition_id
            WHERE s.status = 'queued'
              AND (s.next_retry_at IS NULL OR s.next_retry_at <= v_ts)
              AND e.status IN ('queued', 'running')
              AND NOT EXISTS (
                  SELECT 1 FROM public.autonomous_execution_states st
                  WHERE st.store_id = s.store_id AND st.status = 'paused'
              )
              AND (
                  SELECT count(*) FROM public.workflow_execution_steps rs
                  WHERE rs.workflow_execution_id = s.workflow_execution_id
                    AND rs.status = 'running'
              ) < wd.max_parallel_steps
            ORDER BY s.created_at ASC, s.id ASC
            LIMIT 1
            FOR UPDATE OF s SKIP LOCKED;

            IF NOT FOUND THEN
                RETURN;
            END IF;

            INSERT INTO public.autonomous_execution_states (
                id, organization_id, store_id, status, updated_at
            ) VALUES (
                gen_random_uuid(), v_step.organization_id, v_step.store_id, 'active', v_ts
            )
            ON CONFLICT ON CONSTRAINT uq_auto_exec_states_store_id DO NOTHING;

            SELECT st.status INTO v_state_status
            FROM public.autonomous_execution_states st
            WHERE st.store_id = v_step.store_id
            FOR UPDATE;

            IF v_state_status = 'paused' THEN
                RETURN;
            END IF;

            UPDATE public.workflow_execution_steps s
            SET status = 'running',
                lease_owner = p_worker_id,
                lease_expires_at = v_ts + make_interval(secs => v_lease),
                started_at = COALESCE(s.started_at, v_ts),
                updated_at = v_ts
            WHERE s.id = v_step.id;

            UPDATE public.workflow_executions e
            SET status = 'running',
                started_at = COALESCE(e.started_at, v_ts),
                updated_at = v_ts
            WHERE e.id = v_step.workflow_execution_id
              AND e.status = 'queued';

            RETURN QUERY
            SELECT v_step.id, v_step.workflow_execution_id, v_step.organization_id, v_step.store_id;
        END;
        $$;

        CREATE OR REPLACE FUNCTION security_ctx.worker_recover_expired_workflow_leases(
            p_now timestamptz DEFAULT now(),
            p_backoff_base_seconds integer DEFAULT 15,
            p_limit integer DEFAULT 50
        )
        RETURNS TABLE (
            requeued_count integer,
            failed_count integer,
            reconciliation_count integer
        )
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, security_ctx
        AS $$
        DECLARE
            v_ts timestamptz := COALESCE(p_now, now());
            v_base integer := GREATEST(1, LEAST(COALESCE(p_backoff_base_seconds, 15), 600));
            v_lim integer := GREATEST(1, LEAST(COALESCE(p_limit, 50), 200));
            v_step public.workflow_execution_steps%ROWTYPE;
            v_rw_class text;
            v_idem_mode text;
            v_requeued integer := 0;
            v_failed integer := 0;
            v_reconcile integer := 0;
            v_backoff integer;
            v_on_failure text;
        BEGIN
            FOR v_step IN
                SELECT s.*
                FROM public.workflow_execution_steps s
                WHERE s.status = 'running'
                  AND s.lease_expires_at IS NOT NULL
                  AND s.lease_expires_at <= v_ts
                ORDER BY s.lease_expires_at ASC
                LIMIT v_lim
                FOR UPDATE SKIP LOCKED
            LOOP
                v_rw_class := NULL;
                v_idem_mode := NULL;
                IF v_step.capability_version_id IS NOT NULL THEN
                    SELECT cv.rw_classification, cv.idempotency_mode
                    INTO v_rw_class, v_idem_mode
                    FROM public.capability_versions cv
                    WHERE cv.id = v_step.capability_version_id;
                END IF;

                IF v_rw_class = 'write' AND v_idem_mode = 'non_idempotent' THEN
                    UPDATE public.workflow_execution_steps
                    SET lease_owner = NULL,
                        lease_expires_at = NULL,
                        updated_at = v_ts,
                        status = 'reconciliation_required',
                        error_code = 'EXECUTING_LEASE_EXPIRED',
                        error_summary = (
                            'Lease expired during non-idempotent write; '
                            'manual reconciliation required.'
                        )
                    WHERE id = v_step.id;

                    UPDATE public.workflow_executions
                    SET status = 'reconciliation_required',
                        error_code = 'EXECUTING_LEASE_EXPIRED',
                        error_summary = 'Step requires manual reconciliation after lease expiry.',
                        updated_at = v_ts
                    WHERE id = v_step.workflow_execution_id
                      AND status IN ('queued', 'running', 'awaiting_approval');

                    v_reconcile := v_reconcile + 1;
                ELSIF v_step.attempt_count < v_step.max_retries THEN
                    v_backoff := v_base * power(2, v_step.attempt_count)::integer;
                    UPDATE public.workflow_execution_steps
                    SET lease_owner = NULL,
                        lease_expires_at = NULL,
                        updated_at = v_ts,
                        attempt_count = v_step.attempt_count + 1,
                        status = 'queued',
                        next_retry_at = v_ts + make_interval(secs => v_backoff),
                        error_code = 'LEASE_EXPIRED_RETRY',
                        error_summary = 'Worker lease expired; requeued with backoff.'
                    WHERE id = v_step.id;
                    v_requeued := v_requeued + 1;
                ELSE
                    UPDATE public.workflow_execution_steps
                    SET lease_owner = NULL,
                        lease_expires_at = NULL,
                        updated_at = v_ts,
                        completed_at = v_ts,
                        status = 'failed',
                        error_code = 'MAX_RETRIES_EXCEEDED',
                        error_summary = 'Worker lease expired and max retries exceeded.'
                    WHERE id = v_step.id;

                    v_on_failure := COALESCE(
                        v_step.step_spec_snapshot_json ->> 'on_failure',
                        'fail_fast'
                    );
                    IF v_on_failure = 'fail_fast' THEN
                        UPDATE public.workflow_executions
                        SET status = 'failed',
                            error_code = 'MAX_RETRIES_EXCEEDED',
                            error_summary = 'Step lease expired and max retries exceeded.',
                            completed_at = v_ts,
                            updated_at = v_ts
                        WHERE id = v_step.workflow_execution_id
                          AND status IN ('queued', 'running');
                    END IF;

                    v_failed := v_failed + 1;
                END IF;
            END LOOP;

            RETURN QUERY SELECT v_requeued, v_failed, v_reconcile;
        END;
        $$;

        REVOKE ALL ON FUNCTION
            security_ctx.worker_claim_next_workflow_step(text, integer, timestamptz) FROM PUBLIC;
        REVOKE ALL ON FUNCTION
            security_ctx.worker_recover_expired_workflow_leases(timestamptz, integer, integer)
            FROM PUBLIC;

        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_runtime') THEN
                GRANT EXECUTE ON FUNCTION
                    security_ctx.worker_claim_next_workflow_step(text, integer, timestamptz)
                    TO app_runtime;
                GRANT EXECUTE ON FUNCTION
                    security_ctx.worker_recover_expired_workflow_leases(
                        timestamptz, integer, integer
                    )
                    TO app_runtime;
            END IF;
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'analytics_readonly') THEN
                REVOKE ALL ON FUNCTION
                    security_ctx.worker_claim_next_workflow_step(text, integer, timestamptz)
                    FROM analytics_readonly;
                REVOKE ALL ON FUNCTION
                    security_ctx.worker_recover_expired_workflow_leases(
                        timestamptz, integer, integer
                    )
                    FROM analytics_readonly;
            END IF;
        END
        $$;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        CREATE OR REPLACE FUNCTION security_ctx.set_context(
            p_organization_id uuid,
            p_store_id uuid,
            p_actor_role text,
            p_scope_mode text,
            p_actor_user_id uuid DEFAULT NULL,
            p_job_id uuid DEFAULT NULL
        )
        RETURNS void
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, security_ctx
        AS $$
        DECLARE
            v_pid integer := pg_backend_pid();
            v_txid xid8 := pg_current_xact_id();
            v_existing security_ctx.active_contexts%ROWTYPE;
            v_job_valid boolean := false;
        BEGIN
            IF p_organization_id IS NULL THEN
                RAISE EXCEPTION 'security_ctx: organization_id is required';
            END IF;
            IF p_scope_mode NOT IN ('store', 'org_wide') THEN
                RAISE EXCEPTION 'security_ctx: invalid scope_mode';
            END IF;
            IF p_actor_role NOT IN (
                'Administrator', 'Manager', 'system_worker', 'system_scheduler', 'system_sync'
            ) THEN
                RAISE EXCEPTION 'security_ctx: invalid actor_role';
            END IF;

            IF NOT EXISTS (
                SELECT 1 FROM public.organizations o WHERE o.id = p_organization_id
            ) THEN
                RAISE EXCEPTION 'security_ctx: unknown organization_id';
            END IF;

            IF p_store_id IS NOT NULL AND NOT EXISTS (
                SELECT 1 FROM public.stores s
                WHERE s.id = p_store_id
                  AND s.organization_id = p_organization_id
                  AND s.is_active = true
            ) THEN
                RAISE EXCEPTION
                    'security_ctx: store_id does not belong to organization_id or is inactive';
            END IF;

            IF p_actor_role = 'Manager' THEN
                IF p_scope_mode <> 'store' OR p_store_id IS NULL OR p_actor_user_id IS NULL THEN
                    RAISE EXCEPTION
                        'security_ctx: Manager requires store scope, store_id, and actor_user_id';
                END IF;
                IF NOT EXISTS (
                    SELECT 1 FROM public.users u
                    WHERE u.id = p_actor_user_id
                      AND u.organization_id = p_organization_id
                      AND u.store_id = p_store_id
                      AND u.role = 'Manager'
                      AND u.is_active = true
                ) THEN
                    RAISE EXCEPTION 'security_ctx: unauthorized Manager context';
                END IF;
            ELSIF p_actor_role = 'Administrator' THEN
                IF p_actor_user_id IS NULL THEN
                    RAISE EXCEPTION 'security_ctx: Administrator requires actor_user_id';
                END IF;
                IF p_scope_mode = 'org_wide' AND p_store_id IS NOT NULL THEN
                    RAISE EXCEPTION 'security_ctx: org_wide scope requires NULL store_id';
                END IF;
                IF p_scope_mode = 'store' AND p_store_id IS NULL THEN
                    RAISE EXCEPTION 'security_ctx: store scope requires non-NULL store_id';
                END IF;
                IF NOT EXISTS (
                    SELECT 1 FROM public.users u
                    WHERE u.id = p_actor_user_id
                      AND u.organization_id = p_organization_id
                      AND u.role = 'Administrator'
                      AND u.is_active = true
                ) THEN
                    RAISE EXCEPTION 'security_ctx: unauthorized Administrator context';
                END IF;
            ELSIF p_actor_role = 'system_worker' THEN
                IF p_scope_mode <> 'store'
                   OR p_store_id IS NULL
                   OR p_job_id IS NULL
                   OR p_actor_user_id IS NOT NULL THEN
                    RAISE EXCEPTION
                        'security_ctx: system_worker requires store, job_id, NULL user';
                END IF;
                SELECT EXISTS (
                    SELECT 1 FROM public.autonomous_execution_jobs j
                    WHERE j.id = p_job_id
                      AND j.organization_id = p_organization_id
                      AND j.store_id = p_store_id
                      AND j.status IN ('evaluating', 'executing', 'verifying')
                ) INTO v_job_valid;
                IF NOT v_job_valid THEN
                    RAISE EXCEPTION 'security_ctx: unauthorized system_worker job context';
                END IF;
            ELSIF p_actor_role = 'system_scheduler' THEN
                IF p_scope_mode <> 'store'
                   OR p_store_id IS NULL
                   OR p_actor_user_id IS NOT NULL
                   OR p_job_id IS NOT NULL THEN
                    RAISE EXCEPTION
                        'security_ctx: system_scheduler requires store, store_id, NULL user/job';
                END IF;
            ELSIF p_actor_role = 'system_sync' THEN
                IF p_actor_user_id IS NOT NULL OR p_job_id IS NOT NULL THEN
                    RAISE EXCEPTION
                        'security_ctx: system_sync requires NULL actor_user_id and NULL job_id';
                END IF;
                IF p_scope_mode = 'org_wide' AND p_store_id IS NOT NULL THEN
                    RAISE EXCEPTION 'security_ctx: org_wide sync requires NULL store_id';
                END IF;
                IF p_scope_mode = 'store' AND p_store_id IS NULL THEN
                    RAISE EXCEPTION 'security_ctx: store sync requires non-NULL store_id';
                END IF;
            END IF;

            SELECT * INTO v_existing
            FROM security_ctx.active_contexts ac
            WHERE ac.backend_pid = v_pid AND ac.txid = v_txid;

            IF FOUND THEN
                IF v_existing.organization_id IS DISTINCT FROM p_organization_id
                   OR v_existing.store_id IS DISTINCT FROM p_store_id
                   OR v_existing.actor_role IS DISTINCT FROM p_actor_role
                   OR v_existing.scope_mode IS DISTINCT FROM p_scope_mode
                   OR v_existing.actor_user_id IS DISTINCT FROM p_actor_user_id
                   OR v_existing.job_id IS DISTINCT FROM p_job_id THEN
                    RAISE EXCEPTION
                        'security_ctx: context is immutable within a transaction';
                END IF;
                RETURN;
            END IF;

            INSERT INTO security_ctx.active_contexts (
                backend_pid, txid, organization_id, store_id,
                actor_role, scope_mode, actor_user_id, job_id
            ) VALUES (
                v_pid, v_txid, p_organization_id, p_store_id,
                p_actor_role, p_scope_mode, p_actor_user_id, p_job_id
            );
        END;
        $$;
        """
    )
    op.execute(
        "DROP FUNCTION IF EXISTS "
        "security_ctx.worker_recover_expired_workflow_leases(timestamptz, integer, integer);"
    )
    op.execute(
        "DROP FUNCTION IF EXISTS "
        "security_ctx.worker_claim_next_workflow_step(text, integer, timestamptz);"
    )

    _drop_rls("generated_artifacts")
    _drop_rls("workflow_execution_steps")
    _drop_rls("workflow_executions")
    _drop_rls("workflow_triggers")
    _drop_rls("workflow_definitions")

    op.drop_index("ix_h_approvals_wf_step", table_name="h_approval_requests")
    op.drop_column("h_approval_requests", "workflow_execution_step_id")

    op.drop_table("generated_artifacts")
    op.drop_table("workflow_execution_steps")
    op.drop_table("workflow_executions")
    op.drop_table("workflow_triggers")

    op.execute(
        "DROP TRIGGER IF EXISTS trg_workflow_defs_immutable_published "
        "ON public.workflow_definitions;"
    )
    op.execute("DROP FUNCTION IF EXISTS public.enforce_workflow_definition_immutability();")
    op.drop_table("workflow_definitions")

"""Autonomous Execution tables and supporting composite tenant constraints.

Revision ID: 0006_autonomous_execution
Revises: 0005_proactive_monitoring
Create Date: 2026-12-17
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0006_autonomous_execution"
down_revision: str | Sequence[str] | None = "0005_proactive_monitoring"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Supporting composite unique constraints on existing Feature 001-004 tables
    # (uq_stores_org_id and uq_employees_store_id already exist from 0001/0002)
    op.create_unique_constraint(
        "uq_h_approval_requests_org_store_id",
        "h_approval_requests",
        ["organization_id", "store_id", "id"],
    )
    op.create_unique_constraint(
        "uq_operational_tasks_store_id",
        "operational_tasks",
        ["store_id", "id"],
    )
    op.create_unique_constraint(
        "uq_service_tickets_store_id",
        "service_tickets",
        ["store_id", "id"],
    )
    op.create_unique_constraint(
        "uq_users_org_id",
        "users",
        ["organization_id", "id"],
    )

    op.create_table(
        "autonomous_execution_states",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "organization_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="active"),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column(
            "paused_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("paused_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "resumed_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("resumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint("status IN ('active', 'paused')", name="ck_auto_exec_states_status"),
        sa.UniqueConstraint("store_id", name="uq_auto_exec_states_store_id"),
        sa.ForeignKeyConstraint(
            ["organization_id", "store_id"],
            ["stores.organization_id", "stores.id"],
            ondelete="RESTRICT",
            name="fk_auto_exec_states_org_store",
        ),
    )

    op.create_table(
        "autonomous_execution_jobs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "organization_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("activity_code", sa.String(16), nullable=False),
        sa.Column("classification", sa.String(4), nullable=False),
        sa.Column("trigger_type", sa.String(24), nullable=False),
        sa.Column("source_ref_type", sa.String(64), nullable=False),
        sa.Column("source_ref_id", sa.String(128), nullable=False),
        sa.Column("shortage_scope_key", sa.String(128), nullable=True),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="queued"),
        sa.Column("lifecycle_stage", sa.String(32), nullable=False, server_default="detection"),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_retries", sa.Integer(), nullable=False, server_default="3"),
        sa.Column("next_retry_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("lease_owner", sa.String(128), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("h_approval_request_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("linked_task_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("linked_ticket_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "payload_json",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("verification_evidence_json", postgresql.JSONB(), nullable=True),
        sa.Column("error_code", sa.String(64), nullable=True),
        sa.Column("error_summary", sa.Text(), nullable=True),
        sa.Column("triggered_at_sim_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "activity_code IN ('AUT-11', 'AUT-12', 'AUT-13', 'AUT-22', 'AUT-30')",
            name="ck_auto_exec_jobs_activity",
        ),
        sa.CheckConstraint("classification IN ('A', 'H')", name="ck_auto_exec_jobs_classification"),
        sa.CheckConstraint(
            "trigger_type IN ('scheduled', 'event_replay', 'monitoring_finding', 'manual')",
            name="ck_auto_exec_jobs_trigger_type",
        ),
        sa.CheckConstraint(
            "status IN ('queued', 'evaluating', 'awaiting_task_completion', "
            "'awaiting_h_approval', 'executing', 'verifying', 'completed', "
            "'blocked', 'failed', 'rejected', 'expired', 'reconciliation_required')",
            name="ck_auto_exec_jobs_status",
        ),
        sa.CheckConstraint(
            "lifecycle_stage IN ('detection', 'eligibility', 'preparation', "
            "'authorization', 'execution', 'verification', 'completion')",
            name="ck_auto_exec_jobs_stage",
        ),
        sa.CheckConstraint("attempt_count >= 0", name="ck_auto_exec_jobs_attempt_non_neg"),
        sa.CheckConstraint("max_retries >= 0", name="ck_auto_exec_jobs_max_retries_non_neg"),
        sa.UniqueConstraint(
            "organization_id",
            "store_id",
            "idempotency_key",
            name="uq_auto_exec_jobs_tenant_idem",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "store_id"],
            ["stores.organization_id", "stores.id"],
            ondelete="RESTRICT",
            name="fk_auto_exec_jobs_org_store",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "store_id", "h_approval_request_id"],
            [
                "h_approval_requests.organization_id",
                "h_approval_requests.store_id",
                "h_approval_requests.id",
            ],
            ondelete="RESTRICT",
            name="fk_auto_exec_jobs_h_approval",
        ),
        sa.ForeignKeyConstraint(
            ["store_id", "linked_task_id"],
            ["operational_tasks.store_id", "operational_tasks.id"],
            ondelete="RESTRICT",
            name="fk_auto_exec_jobs_linked_task",
        ),
        sa.ForeignKeyConstraint(
            ["store_id", "linked_ticket_id"],
            ["service_tickets.store_id", "service_tickets.id"],
            ondelete="RESTRICT",
            name="fk_auto_exec_jobs_linked_ticket",
        ),
    )

    op.create_index(
        "uq_auto_exec_jobs_active_shortage_scope",
        "autonomous_execution_jobs",
        ["organization_id", "store_id", "shortage_scope_key"],
        unique=True,
        postgresql_where=sa.text(
            "shortage_scope_key IS NOT NULL "
            "AND activity_code IN ('AUT-12', 'AUT-13') "
            "AND status IN ('queued', 'evaluating', 'awaiting_h_approval', "
            "'executing', 'verifying', 'reconciliation_required')"
        ),
    )
    op.create_index(
        "ix_auto_exec_jobs_claim",
        "autonomous_execution_jobs",
        ["status", "next_retry_at", "lease_expires_at", "created_at"],
        postgresql_where=sa.text("status IN ('queued', 'evaluating', 'executing', 'verifying')"),
    )
    op.create_index(
        "ix_auto_exec_jobs_h_approval",
        "autonomous_execution_jobs",
        ["h_approval_request_id"],
        postgresql_where=sa.text("h_approval_request_id IS NOT NULL"),
    )
    op.create_index(
        "ix_auto_exec_jobs_linked_task",
        "autonomous_execution_jobs",
        ["linked_task_id"],
        postgresql_where=sa.text("linked_task_id IS NOT NULL"),
    )

    op.create_table(
        "simulated_notifications",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "organization_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("task_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("recipient_type", sa.String(16), nullable=False),
        sa.Column("recipient_employee_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("recipient_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("notification_type", sa.String(24), nullable=False),
        sa.Column("escalation_level", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("sent_at_sim_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "recipient_type IN ('employee', 'manager')",
            name="ck_sim_notifications_recipient_type",
        ),
        sa.CheckConstraint(
            "notification_type IN ('reminder', 'escalation')",
            name="ck_sim_notifications_type",
        ),
        sa.CheckConstraint(
            "escalation_level >= 0",
            name="ck_sim_notifications_esc_level_non_neg",
        ),
        sa.CheckConstraint(
            "(recipient_type = 'employee' AND recipient_employee_id IS NOT NULL "
            "AND recipient_user_id IS NULL) OR "
            "(recipient_type = 'manager' AND recipient_user_id IS NOT NULL "
            "AND recipient_employee_id IS NULL)",
            name="ck_sim_notifications_single_recipient",
        ),
        sa.UniqueConstraint(
            "organization_id",
            "store_id",
            "idempotency_key",
            name="uq_sim_notifications_tenant_idem",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "store_id"],
            ["stores.organization_id", "stores.id"],
            ondelete="RESTRICT",
            name="fk_sim_notifications_org_store",
        ),
        sa.ForeignKeyConstraint(
            ["store_id", "task_id"],
            ["operational_tasks.store_id", "operational_tasks.id"],
            ondelete="RESTRICT",
            name="fk_sim_notifications_store_task",
        ),
        sa.ForeignKeyConstraint(
            ["store_id", "recipient_employee_id"],
            ["employees.store_id", "employees.id"],
            ondelete="RESTRICT",
            name="fk_sim_notifications_store_employee",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "recipient_user_id"],
            ["users.organization_id", "users.id"],
            ondelete="RESTRICT",
            name="fk_sim_notifications_org_user",
        ),
    )
    op.create_index(
        "ix_sim_notifications_store_task_sent",
        "simulated_notifications",
        ["store_id", "task_id", "sent_at_sim_time"],
    )


def downgrade() -> None:
    op.drop_index("ix_sim_notifications_store_task_sent", table_name="simulated_notifications")
    op.drop_table("simulated_notifications")
    op.drop_index("ix_auto_exec_jobs_linked_task", table_name="autonomous_execution_jobs")
    op.drop_index("ix_auto_exec_jobs_h_approval", table_name="autonomous_execution_jobs")
    op.drop_index("ix_auto_exec_jobs_claim", table_name="autonomous_execution_jobs")
    op.drop_index(
        "uq_auto_exec_jobs_active_shortage_scope",
        table_name="autonomous_execution_jobs",
    )
    op.drop_table("autonomous_execution_jobs")
    op.drop_table("autonomous_execution_states")
    op.drop_constraint("uq_users_org_id", "users", type_="unique")
    op.drop_constraint("uq_service_tickets_store_id", "service_tickets", type_="unique")
    op.drop_constraint("uq_operational_tasks_store_id", "operational_tasks", type_="unique")
    op.drop_constraint(
        "uq_h_approval_requests_org_store_id",
        "h_approval_requests",
        type_="unique",
    )


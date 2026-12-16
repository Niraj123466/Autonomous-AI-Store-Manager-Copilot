"""Proactive Monitoring tables (monitoring_states, monitoring_runs, monitoring_findings).

Revision ID: 0005_proactive_monitoring
Revises: 0004_conversational_copilot
Create Date: 2026-12-17
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0005_proactive_monitoring"
down_revision: str | Sequence[str] | None = "0004_conversational_copilot"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "monitoring_states",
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
        sa.CheckConstraint("status IN ('active', 'paused')", name="ck_monitoring_states_status"),
        sa.UniqueConstraint("store_id", name="uq_monitoring_states_store_id"),
        sa.ForeignKeyConstraint(
            ["organization_id", "store_id"],
            ["stores.organization_id", "stores.id"],
            ondelete="RESTRICT",
            name="fk_monitoring_states_org_store",
        ),
    )

    op.create_table(
        "monitoring_runs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "organization_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("trigger_type", sa.String(24), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=True),
        sa.Column(
            "triggered_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("evaluated_at_sim_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column(
            "activity_results_json",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("findings_created", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("findings_updated", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("findings_resolved", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error_summary", sa.Text(), nullable=True),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "trigger_type IN ('manual', 'event_replay', 'scheduled')",
            name="ck_monitoring_runs_trigger_type",
        ),
        sa.CheckConstraint(
            "status IN ('running', 'completed', 'partial_failure', 'blocked', 'failed', 'skipped_paused')",
            name="ck_monitoring_runs_status",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "store_id"],
            ["stores.organization_id", "stores.id"],
            ondelete="RESTRICT",
            name="fk_monitoring_runs_org_store",
        ),
    )
    op.create_index(
        "uq_monitoring_runs_store_idempotency",
        "monitoring_runs",
        ["store_id", "idempotency_key"],
        unique=True,
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
    )
    op.create_index(
        "ix_monitoring_runs_store_started",
        "monitoring_runs",
        ["store_id", sa.text("started_at DESC")],
    )

    op.create_table(
        "monitoring_findings",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "organization_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("activity_id", sa.String(16), nullable=False),
        sa.Column("dedup_key", sa.String(255), nullable=False),
        sa.Column("target_entity_type", sa.String(64), nullable=False),
        sa.Column("target_entity_id", sa.String(128), nullable=False),
        sa.Column("severity", sa.String(16), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="open"),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("business_impact", sa.Text(), nullable=False),
        sa.Column(
            "evidence_json",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "recommended_actions_json",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "first_detected_run_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("monitoring_runs.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "last_observed_run_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("monitoring_runs.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("first_detected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "acknowledged_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("acknowledgement_note", sa.Text(), nullable=True),
        sa.Column(
            "resolved_run_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("monitoring_runs.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolution_evidence_json", postgresql.JSONB(), nullable=True),
        sa.Column(
            "dismissed_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("dismissed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("dismissal_note", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "activity_id IN ('MON-01', 'MON-05', 'MON-07', 'MON-09')",
            name="ck_monitoring_findings_activity_id",
        ),
        sa.CheckConstraint(
            "severity IN ('critical', 'high', 'medium', 'low')",
            name="ck_monitoring_findings_severity",
        ),
        sa.CheckConstraint(
            "status IN ('open', 'acknowledged', 'resolved', 'dismissed')",
            name="ck_monitoring_findings_status",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "store_id"],
            ["stores.organization_id", "stores.id"],
            ondelete="RESTRICT",
            name="fk_monitoring_findings_org_store",
        ),
    )
    op.create_index(
        "uq_monitoring_findings_active_dedup",
        "monitoring_findings",
        ["store_id", "dedup_key"],
        unique=True,
        postgresql_where=sa.text("status IN ('open', 'acknowledged')"),
    )
    op.create_index(
        "ix_monitoring_findings_store_status_sev",
        "monitoring_findings",
        ["store_id", "status", "severity", sa.text("last_observed_at DESC")],
    )


def downgrade() -> None:
    op.drop_index("ix_monitoring_findings_store_status_sev", table_name="monitoring_findings")
    op.drop_index("uq_monitoring_findings_active_dedup", table_name="monitoring_findings")
    op.drop_table("monitoring_findings")
    op.drop_index("ix_monitoring_runs_store_started", table_name="monitoring_runs")
    op.drop_index("uq_monitoring_runs_store_idempotency", table_name="monitoring_runs")
    op.drop_table("monitoring_runs")
    op.drop_table("monitoring_states")


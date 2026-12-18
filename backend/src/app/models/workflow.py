"""SQLAlchemy ORM models for Phase 3 Workflow Engine & Generated Artifacts."""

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
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class WorkflowDefinition(Base):
    """Versioned, immutable-once-published DAG workflow blueprint."""

    __tablename__ = "workflow_definitions"
    __table_args__ = (
        CheckConstraint(
            "organization_id IS NOT NULL OR store_id IS NULL",
            name="ck_workflow_defs_global_null_store",
        ),
        CheckConstraint("version_number >= 1", name="ck_workflow_defs_version_pos"),
        CheckConstraint("schema_version >= 1", name="ck_workflow_defs_schema_ver_pos"),
        CheckConstraint(
            "max_parallel_steps >= 1 AND max_parallel_steps <= 16",
            name="ck_workflow_defs_max_parallel",
        ),
        CheckConstraint(
            "status IN ('draft', 'published', 'disabled', 'archived')",
            name="ck_workflow_defs_status",
        ),
        ForeignKeyConstraint(
            ["organization_id", "store_id"],
            ["stores.organization_id", "stores.id"],
            ondelete="RESTRICT",
            name="fk_workflow_defs_org_store",
        ),
        Index("ix_workflow_defs_activity_ver", "activity_version_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=True,
    )
    store_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    workflow_key: Mapped[str] = mapped_column(String(64), nullable=False)
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    activity_version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("activity_versions.id", ondelete="RESTRICT"),
        nullable=True,
    )
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="draft", server_default=text("'draft'")
    )
    schema_version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )
    steps_spec_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    retry_policy_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    max_parallel_steps: Mapped[int] = mapped_column(
        Integer, nullable=False, default=4, server_default=text("4")
    )
    spec_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    published_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    activity_version = relationship("ActivityVersion", foreign_keys=[activity_version_id])


class WorkflowTrigger(Base):
    """Manager-configurable manual, scheduled, or business-event workflow trigger."""

    __tablename__ = "workflow_triggers"
    __table_args__ = (
        CheckConstraint(
            "trigger_type IN ('manual', 'schedule', 'business_event')",
            name="ck_wf_triggers_type",
        ),
        CheckConstraint(
            "schedule_clock_mode IN ('simulated', 'wall_utc')",
            name="ck_wf_triggers_clock_mode",
        ),
        CheckConstraint("cooldown_seconds >= 0", name="ck_wf_triggers_cooldown_non_neg"),
        CheckConstraint(
            "trigger_type != 'schedule' OR schedule_cron IS NOT NULL",
            name="ck_wf_triggers_schedule_requires_cron",
        ),
        CheckConstraint(
            "trigger_type != 'business_event' OR event_type IS NOT NULL",
            name="ck_wf_triggers_event_requires_type",
        ),
        ForeignKeyConstraint(
            ["organization_id", "store_id"],
            ["stores.organization_id", "stores.id"],
            ondelete="RESTRICT",
            name="fk_wf_triggers_org_store",
        ),
        Index(
            "ix_wf_triggers_due_schedule",
            "is_enabled",
            "trigger_type",
            "next_fire_at",
            postgresql_where=text("is_enabled = true AND trigger_type = 'schedule'"),
        ),
        Index(
            "ix_wf_triggers_event_lookup",
            "organization_id",
            "event_type",
            "is_enabled",
            postgresql_where=text("is_enabled = true AND trigger_type = 'business_event'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    store_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    activity_definition_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("activity_definitions.id", ondelete="RESTRICT"),
        nullable=False,
    )
    workflow_definition_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("workflow_definitions.id", ondelete="RESTRICT"),
        nullable=True,
    )
    trigger_type: Mapped[str] = mapped_column(String(24), nullable=False)
    is_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    schedule_cron: Mapped[str | None] = mapped_column(String(64), nullable=True)
    schedule_clock_mode: Mapped[str] = mapped_column(
        String(16), nullable=False, default="simulated", server_default=text("'simulated'")
    )
    event_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    event_filter_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    default_input_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    cooldown_seconds: Mapped[int] = mapped_column(
        Integer, nullable=False, default=300, server_default=text("300")
    )
    last_fired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    next_fire_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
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

    activity_definition = relationship("ActivityDefinition", foreign_keys=[activity_definition_id])
    workflow_definition = relationship("WorkflowDefinition", foreign_keys=[workflow_definition_id])


class WorkflowExecution(Base):
    """Store-scoped runtime workflow run pinned to exact activity & workflow versions."""

    __tablename__ = "workflow_executions"
    __table_args__ = (
        CheckConstraint(
            "trigger_type IN ('manual', 'schedule', 'business_event', 'copilot', 'event_replay')",
            name="ck_workflow_execs_trigger_type",
        ),
        CheckConstraint(
            "status IN ('queued', 'running', 'awaiting_approval', 'paused_blocked', "
            "'completed', 'failed', 'cancelled', 'reconciliation_required')",
            name="ck_workflow_execs_status",
        ),
        ForeignKeyConstraint(
            ["organization_id", "store_id"],
            ["stores.organization_id", "stores.id"],
            ondelete="RESTRICT",
            name="fk_workflow_execs_org_store",
        ),
        UniqueConstraint(
            "organization_id",
            "store_id",
            "idempotency_key",
            name="uq_workflow_execs_tenant_idem",
        ),
        UniqueConstraint(
            "id",
            "organization_id",
            "store_id",
            name="uq_workflow_execs_id_org_store",
        ),
        Index(
            "uq_workflow_execs_active_concurrency",
            "organization_id",
            "store_id",
            "concurrency_key",
            unique=True,
            postgresql_where=text(
                "concurrency_key IS NOT NULL "
                "AND status IN ('queued', 'running', 'awaiting_approval', 'paused_blocked')"
            ),
        ),
        Index(
            "ix_workflow_execs_store_status",
            "organization_id",
            "store_id",
            "status",
            "created_at",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    store_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    activity_definition_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("activity_definitions.id", ondelete="RESTRICT"),
        nullable=True,
    )
    activity_version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("activity_versions.id", ondelete="RESTRICT"),
        nullable=True,
    )
    workflow_definition_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("workflow_definitions.id", ondelete="RESTRICT"),
        nullable=False,
    )
    workflow_trigger_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("workflow_triggers.id", ondelete="SET NULL"),
        nullable=True,
    )
    trigger_type: Mapped[str] = mapped_column(String(24), nullable=False)
    triggered_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    concurrency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="queued", server_default=text("'queued'")
    )
    input_context_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    output_result_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    triggered_at_sim_time: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    workflow_definition = relationship("WorkflowDefinition", foreign_keys=[workflow_definition_id])
    steps = relationship(
        "WorkflowExecutionStep",
        back_populates="workflow_execution",
        cascade="all, delete-orphan",
    )


class WorkflowExecutionStep(Base):
    """Per-step DAG runtime state, worker lease, policy/approval links, and step snapshot."""

    __tablename__ = "workflow_execution_steps"
    __table_args__ = (
        CheckConstraint("step_type IN ('capability', 'condition')", name="ck_wf_exec_steps_type"),
        CheckConstraint(
            "status IN ('pending', 'queued', 'running', 'awaiting_approval', "
            "'completed', 'skipped', 'failed', 'reconciliation_required', 'cancelled')",
            name="ck_wf_exec_steps_status",
        ),
        CheckConstraint("attempt_count >= 0", name="ck_wf_exec_steps_attempt_non_neg"),
        CheckConstraint("max_retries >= 0", name="ck_wf_exec_steps_max_retries_non_neg"),
        ForeignKeyConstraint(
            ["organization_id", "store_id"],
            ["stores.organization_id", "stores.id"],
            ondelete="RESTRICT",
            name="fk_wf_exec_steps_org_store",
        ),
        ForeignKeyConstraint(
            ["workflow_execution_id", "organization_id", "store_id"],
            [
                "workflow_executions.id",
                "workflow_executions.organization_id",
                "workflow_executions.store_id",
            ],
            ondelete="CASCADE",
            name="fk_wf_exec_steps_parent_scope",
        ),
        UniqueConstraint(
            "workflow_execution_id",
            "step_key",
            name="uq_wf_exec_steps_exec_key",
        ),
        UniqueConstraint(
            "organization_id",
            "store_id",
            "idempotency_key",
            name="uq_wf_exec_steps_tenant_idem",
        ),
        Index(
            "ix_wf_exec_steps_claim",
            "status",
            "next_retry_at",
            "lease_expires_at",
            "created_at",
            postgresql_where=text("status IN ('queued', 'running')"),
        ),
        Index(
            "ix_wf_exec_steps_h_approval",
            "h_approval_request_id",
            postgresql_where=text("h_approval_request_id IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    store_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    workflow_execution_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    step_key: Mapped[str] = mapped_column(String(64), nullable=False)
    step_type: Mapped[str] = mapped_column(String(24), nullable=False)
    capability_key: Mapped[str | None] = mapped_column(String(160), nullable=True)
    capability_version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("capability_versions.id", ondelete="RESTRICT"),
        nullable=True,
    )
    policy_evaluation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("policy_evaluation_logs.id", ondelete="SET NULL"),
        nullable=True,
    )
    h_approval_request_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("h_approval_requests.id", ondelete="RESTRICT"),
        nullable=True,
    )
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="pending", server_default=text("'pending'")
    )
    attempt_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    max_retries: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    lease_owner: Mapped[str | None] = mapped_column(String(128), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    step_spec_snapshot_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    input_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    output_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    verification_evidence_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    workflow_execution = relationship("WorkflowExecution", back_populates="steps")
    h_approval_request = relationship(
        "HApprovalRequest",
        foreign_keys=[h_approval_request_id],
    )


class GeneratedArtifact(Base):
    """Structured artifact produced by workflows, Copilot, or monitoring runs."""

    __tablename__ = "generated_artifacts"
    __table_args__ = (
        CheckConstraint(
            "artifact_type IN ('sql_query_result', 'report', 'chart_spec', "
            "'activity_draft', 'export')",
            name="ck_generated_artifacts_type",
        ),
        CheckConstraint(
            "source_type IN ('copilot_message', 'workflow_execution', "
            "'monitoring_run', 'manual')",
            name="ck_generated_artifacts_source_type",
        ),
        ForeignKeyConstraint(
            ["organization_id", "store_id"],
            ["stores.organization_id", "stores.id"],
            ondelete="RESTRICT",
            name="fk_generated_artifacts_org_store",
        ),
        Index(
            "ix_generated_artifacts_scope_source",
            "organization_id",
            "store_id",
            "source_type",
            "source_id",
        ),
        Index(
            "ix_generated_artifacts_expires",
            "expires_at",
            postgresql_where=text("expires_at IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    store_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    artifact_type: Mapped[str] = mapped_column(String(32), nullable=False)
    source_type: Mapped[str] = mapped_column(String(32), nullable=False)
    source_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    artifact_payload_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


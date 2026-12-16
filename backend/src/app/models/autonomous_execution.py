"""Autonomous Execution ORM models: AutonomousExecutionState, AutonomousExecutionJob."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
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


class AutonomousExecutionState(Base):
    """Per-store autonomous execution pause/resume operational state (DASH-02)."""

    __tablename__ = "autonomous_execution_states"
    __table_args__ = (
        CheckConstraint(
            "status IN ('active', 'paused')",
            name="ck_auto_exec_states_status",
        ),
        UniqueConstraint("store_id", name="uq_auto_exec_states_store_id"),
        ForeignKeyConstraint(
            ["organization_id", "store_id"],
            ["stores.organization_id", "stores.id"],
            ondelete="RESTRICT",
            name="fk_auto_exec_states_org_store",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    store_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="active")
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    paused_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    paused_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resumed_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    resumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class AutonomousExecutionJob(Base):
    """PostgreSQL-backed persistent execution queue and lifecycle record (ADR-031)."""

    __tablename__ = "autonomous_execution_jobs"
    __table_args__ = (
        CheckConstraint(
            "activity_code IN ('AUT-11', 'AUT-12', 'AUT-13', 'AUT-22', 'AUT-30')",
            name="ck_auto_exec_jobs_activity",
        ),
        CheckConstraint(
            "classification IN ('A', 'H')",
            name="ck_auto_exec_jobs_classification",
        ),
        CheckConstraint(
            "trigger_type IN ('scheduled', 'event_replay', 'monitoring_finding', 'manual')",
            name="ck_auto_exec_jobs_trigger_type",
        ),
        CheckConstraint(
            "status IN ('queued', 'evaluating', 'awaiting_task_completion', "
            "'awaiting_h_approval', 'executing', 'verifying', 'completed', "
            "'blocked', 'failed', 'rejected', 'expired', 'reconciliation_required')",
            name="ck_auto_exec_jobs_status",
        ),
        CheckConstraint(
            "lifecycle_stage IN ('detection', 'eligibility', 'preparation', "
            "'authorization', 'execution', 'verification', 'completion')",
            name="ck_auto_exec_jobs_stage",
        ),
        CheckConstraint("attempt_count >= 0", name="ck_auto_exec_jobs_attempt_non_neg"),
        CheckConstraint("max_retries >= 0", name="ck_auto_exec_jobs_max_retries_non_neg"),
        UniqueConstraint(
            "organization_id",
            "store_id",
            "idempotency_key",
            name="uq_auto_exec_jobs_tenant_idem",
        ),
        ForeignKeyConstraint(
            ["organization_id", "store_id"],
            ["stores.organization_id", "stores.id"],
            ondelete="RESTRICT",
            name="fk_auto_exec_jobs_org_store",
        ),
        ForeignKeyConstraint(
            ["organization_id", "store_id", "h_approval_request_id"],
            [
                "h_approval_requests.organization_id",
                "h_approval_requests.store_id",
                "h_approval_requests.id",
            ],
            ondelete="RESTRICT",
            name="fk_auto_exec_jobs_h_approval",
        ),
        ForeignKeyConstraint(
            ["store_id", "linked_task_id"],
            ["operational_tasks.store_id", "operational_tasks.id"],
            ondelete="RESTRICT",
            name="fk_auto_exec_jobs_linked_task",
        ),
        ForeignKeyConstraint(
            ["store_id", "linked_ticket_id"],
            ["service_tickets.store_id", "service_tickets.id"],
            ondelete="RESTRICT",
            name="fk_auto_exec_jobs_linked_ticket",
        ),
        Index(
            "uq_auto_exec_jobs_active_shortage_scope",
            "organization_id",
            "store_id",
            "shortage_scope_key",
            unique=True,
            postgresql_where=text(
                "shortage_scope_key IS NOT NULL "
                "AND activity_code IN ('AUT-12', 'AUT-13') "
                "AND status IN ('queued', 'evaluating', 'awaiting_h_approval', "
                "'executing', 'verifying', 'reconciliation_required')"
            ),
        ),
        Index(
            "ix_auto_exec_jobs_claim",
            "status",
            "next_retry_at",
            "lease_expires_at",
            "created_at",
            postgresql_where=text(
                "status IN ('queued', 'evaluating', 'executing', 'verifying')"
            ),
        ),
        Index(
            "ix_auto_exec_jobs_h_approval",
            "h_approval_request_id",
            postgresql_where=text("h_approval_request_id IS NOT NULL"),
        ),
        Index(
            "ix_auto_exec_jobs_linked_task",
            "linked_task_id",
            postgresql_where=text("linked_task_id IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    store_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    activity_code: Mapped[str] = mapped_column(String(16), nullable=False)
    classification: Mapped[str] = mapped_column(String(4), nullable=False)
    trigger_type: Mapped[str] = mapped_column(String(24), nullable=False)
    source_ref_type: Mapped[str] = mapped_column(String(64), nullable=False)
    source_ref_id: Mapped[str] = mapped_column(String(128), nullable=False)
    shortage_scope_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, server_default="queued")
    lifecycle_stage: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default="detection"
    )
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    max_retries: Mapped[int] = mapped_column(Integer, nullable=False, server_default="3")
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    lease_owner: Mapped[str | None] = mapped_column(String(128), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    h_approval_request_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    linked_task_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    linked_ticket_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    payload_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default="{}"
    )
    verification_evidence_json: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB, nullable=True
    )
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
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


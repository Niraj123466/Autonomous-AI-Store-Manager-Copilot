"""HApprovalRequest ORM model for reusable formal H-type approvals (Feature 004)."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class HApprovalRequest(Base):
    """Reusable formal H-type approval record decoupled from LangGraph and chat confirmation."""

    __tablename__ = "h_approval_requests"
    __table_args__ = (
        CheckConstraint(
            "approval_status IN "
            "('pending', 'approved', 'rejected', 'expired', 'cancelled', 'invalidated')",
            name="ck_h_approvals_approval_status",
        ),
        CheckConstraint(
            "execution_status IN ('not_started', 'executing', 'completed', "
            "'failed', 'blocked', 'reconciliation_required')",
            name="ck_h_approvals_execution_status",
        ),
        CheckConstraint(
            "execution_status = 'not_started' OR approval_status = 'approved'",
            name="ck_h_approvals_exec_requires_approved",
        ),
        ForeignKeyConstraint(
            ["organization_id", "store_id"],
            ["stores.organization_id", "stores.id"],
            ondelete="RESTRICT",
            name="fk_h_approvals_org_store",
        ),
        Index(
            "ix_h_approvals_scope_status",
            "organization_id",
            "store_id",
            "approval_status",
            "execution_status",
        ),
        Index(
            "ix_h_approvals_wf_step",
            "workflow_execution_step_id",
            postgresql_where="workflow_execution_step_id IS NOT NULL",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    store_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    activity_code: Mapped[str] = mapped_column(String(32), nullable=False)
    source_channel: Mapped[str] = mapped_column(String(32), nullable=False)
    target_type: Mapped[str] = mapped_column(String(64), nullable=False)
    target_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    requested_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    payload_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default="{}"
    )
    capability_definition_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("capability_definitions.id", ondelete="RESTRICT"),
        nullable=True,
    )
    capability_version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("capability_versions.id", ondelete="RESTRICT"),
        nullable=True,
    )
    canonical_arguments_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    policy_evaluation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("policy_evaluation_logs.id", ondelete="SET NULL"),
        nullable=True,
    )
    workflow_execution_step_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("workflow_execution_steps.id", ondelete="SET NULL"),
        nullable=True,
    )
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    approval_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="pending", server_default="pending"
    )
    execution_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="not_started", server_default="not_started"
    )
    decided_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    decision_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    decision_evidence_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    executed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    workflow_execution_step = relationship(
        "WorkflowExecutionStep",
        foreign_keys=[workflow_execution_step_id],
    )


"""MCPTool ORM model for discovered and governed MCP tools."""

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
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class MCPTool(Base):
    """Tool discovered from an MCPServer with governance approval and activation state."""

    __tablename__ = "mcp_tools"
    __table_args__ = (
        CheckConstraint(
            "discovered_classification IN ('read_only', 'write')",
            name="ck_mcp_tools_discovered_classification",
        ),
        CheckConstraint(
            "effective_classification IN ('read_only', 'write')",
            name="ck_mcp_tools_effective_classification",
        ),
        CheckConstraint(
            "validation_status IN ('valid', 'invalid_schema', 'unavailable')",
            name="ck_mcp_tools_validation_status",
        ),
        CheckConstraint(
            "approval_status IN ('pending_approval', 'approved', 'rejected')",
            name="ck_mcp_tools_approval_status",
        ),
        CheckConstraint(
            "NOT is_active OR (approval_status = 'approved' AND validation_status = 'valid')",
            name="ck_mcp_tools_active_requires_approved_valid",
        ),
        ForeignKeyConstraint(
            ["server_id", "organization_id"],
            ["mcp_servers.id", "mcp_servers.organization_id"],
            ondelete="RESTRICT",
            name="fk_mcp_tools_server_org",
        ),
        ForeignKeyConstraint(
            ["server_id", "organization_id", "store_id"],
            ["mcp_servers.id", "mcp_servers.organization_id", "mcp_servers.store_id"],
            ondelete="RESTRICT",
            name="fk_mcp_tools_server_org_store",
        ),
        UniqueConstraint("server_id", "name", name="uq_mcp_tools_server_name"),
        Index("ix_mcp_tools_server_id", "server_id"),
        Index("ix_mcp_tools_organization_id", "organization_id"),
        Index("ix_mcp_tools_store_id", "store_id"),
        Index(
            "ix_mcp_tools_active_catalog",
            "organization_id",
            "store_id",
            "approval_status",
            "is_active",
            "validation_status",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    server_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("mcp_servers.id", ondelete="RESTRICT"),
        nullable=False,
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    store_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("stores.id", ondelete="RESTRICT"),
        nullable=True,
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    input_schema_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default="{}"
    )
    output_schema_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    schema_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    discovered_classification: Mapped[str] = mapped_column(
        String(32), nullable=False, default="write"
    )
    effective_classification: Mapped[str] = mapped_column(
        String(32), nullable=False, default="write"
    )
    classification_override_reason: Mapped[str | None] = mapped_column(String(512), nullable=True)
    validation_status: Mapped[str] = mapped_column(String(32), nullable=False, default="valid")
    validation_error: Mapped[str | None] = mapped_column(String(512), nullable=True)
    approval_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="pending_approval"
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    action_policy_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default="{}"
    )
    approved_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_discovered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


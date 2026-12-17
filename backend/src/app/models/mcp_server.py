"""MCPServer ORM model for registered external MCP servers."""

import re
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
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


def _default_server_slug(context: Any) -> str:
    """Generate a stable default server_slug when not explicitly supplied."""
    params = context.get_current_parameters() if context is not None else {}
    raw_base = str(params.get("config_key") or params.get("name") or "mcp_server")
    cleaned = re.sub(r"[^a-z0-9]+", "_", raw_base.lower()).strip("_") or "mcp_server"
    row_id = params.get("id") or uuid.uuid4()
    suffix = str(row_id).replace("-", "")[:8]
    return f"{cleaned[:55]}-{suffix}"


class MCPServer(Base):
    """Registered external MCP server scoped to an organization and optional store."""

    __tablename__ = "mcp_servers"
    __table_args__ = (
        CheckConstraint(
            "transport_type IN ('streamable_http', 'stdio')",
            name="ck_mcp_servers_transport_type",
        ),
        CheckConstraint(
            "timeout_seconds > 0 AND timeout_seconds <= 60",
            name="ck_mcp_servers_timeout_seconds",
        ),
        CheckConstraint(
            "connect_timeout_seconds > 0 AND connect_timeout_seconds <= 30",
            name="ck_mcp_servers_connect_timeout_seconds",
        ),
        CheckConstraint(
            "max_retries >= 0 AND max_retries <= 3",
            name="ck_mcp_servers_max_retries",
        ),
        CheckConstraint(
            "registration_source IN ('api', 'config')",
            name="ck_mcp_servers_registration_source",
        ),
        CheckConstraint(
            "health_status IN ('pending', 'healthy', 'degraded', 'unreachable')",
            name="ck_mcp_servers_health_status",
        ),
        CheckConstraint(
            "tenant_context_mode IN "
            "('unconfigured', 'header_bound', 'token_bound', 'single_tenant')",
            name="ck_mcp_servers_tenant_context_mode",
        ),
        ForeignKeyConstraint(
            ["organization_id", "store_id"],
            ["stores.organization_id", "stores.id"],
            ondelete="RESTRICT",
            name="fk_mcp_servers_org_store",
        ),
        UniqueConstraint("id", "organization_id", name="uq_mcp_servers_id_org"),
        UniqueConstraint("id", "organization_id", "store_id", name="uq_mcp_servers_id_org_store"),
        Index("ix_mcp_servers_organization_id", "organization_id"),
        Index("ix_mcp_servers_store_id", "store_id"),
        Index("ix_mcp_servers_deleted_at", "deleted_at"),
        Index(
            "uq_mcp_servers_org_store_name_active",
            "organization_id",
            text("COALESCE(store_id, '00000000-0000-0000-0000-000000000000'::uuid)"),
            "name",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index(
            "uq_mcp_servers_org_store_config_key_active",
            "organization_id",
            text("COALESCE(store_id, '00000000-0000-0000-0000-000000000000'::uuid)"),
            "config_key",
            unique=True,
            postgresql_where=text("deleted_at IS NULL AND config_key IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    store_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    server_slug: Mapped[str] = mapped_column(
        String(64), nullable=False, default=_default_server_slug
    )
    tenant_context_mode: Mapped[str] = mapped_column(
        String(32), nullable=False, default="unconfigured", server_default=text("'unconfigured'")
    )
    config_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    transport_type: Mapped[str] = mapped_column(String(32), nullable=False)
    endpoint_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    auth_config_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default="{}"
    )
    timeout_seconds: Mapped[float] = mapped_column(Float, nullable=False, default=15.0)
    connect_timeout_seconds: Mapped[float] = mapped_column(Float, nullable=False, default=5.0)
    max_retries: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    registration_source: Mapped[str] = mapped_column(String(16), nullable=False, default="api")
    health_status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    health_message: Mapped[str | None] = mapped_column(String(512), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    last_validated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_discovered_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    server_capabilities_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


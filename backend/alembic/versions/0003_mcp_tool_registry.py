"""Dynamic MCP Tool Registry tables (mcp_servers, mcp_tools).

Revision ID: 0003_mcp_tool_registry
Revises: 0002_simulated_systems
Create Date: 2026-12-17
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003_mcp_tool_registry"
down_revision: str | Sequence[str] | None = "0002_simulated_systems"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "mcp_servers",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "organization_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("config_key", sa.String(128), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("transport_type", sa.String(32), nullable=False),
        sa.Column("endpoint_url", sa.String(1024), nullable=True),
        sa.Column(
            "auth_config_json",
            postgresql.JSONB(),
            nullable=False,
            server_default="{}",
        ),
        sa.Column("timeout_seconds", sa.Float(), nullable=False, server_default="15.0"),
        sa.Column("connect_timeout_seconds", sa.Float(), nullable=False, server_default="5.0"),
        sa.Column("max_retries", sa.Integer(), nullable=False, server_default="2"),
        sa.Column("registration_source", sa.String(16), nullable=False, server_default="api"),
        sa.Column("health_status", sa.String(32), nullable=False, server_default="pending"),
        sa.Column("health_message", sa.String(512), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("last_validated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_discovered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("server_capabilities_json", postgresql.JSONB(), nullable=True),
        sa.Column(
            "created_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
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
            "transport_type IN ('streamable_http', 'stdio')",
            name="ck_mcp_servers_transport_type",
        ),
        sa.CheckConstraint(
            "timeout_seconds > 0 AND timeout_seconds <= 60",
            name="ck_mcp_servers_timeout_seconds",
        ),
        sa.CheckConstraint(
            "connect_timeout_seconds > 0 AND connect_timeout_seconds <= 30",
            name="ck_mcp_servers_connect_timeout_seconds",
        ),
        sa.CheckConstraint(
            "max_retries >= 0 AND max_retries <= 3",
            name="ck_mcp_servers_max_retries",
        ),
        sa.CheckConstraint(
            "registration_source IN ('api', 'config')",
            name="ck_mcp_servers_registration_source",
        ),
        sa.CheckConstraint(
            "health_status IN ('pending', 'healthy', 'degraded', 'unreachable')",
            name="ck_mcp_servers_health_status",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "store_id"],
            ["stores.organization_id", "stores.id"],
            ondelete="RESTRICT",
            name="fk_mcp_servers_org_store",
        ),
        sa.UniqueConstraint("id", "organization_id", name="uq_mcp_servers_id_org"),
        sa.UniqueConstraint(
            "id", "organization_id", "store_id", name="uq_mcp_servers_id_org_store"
        ),
    )
    op.create_index("ix_mcp_servers_organization_id", "mcp_servers", ["organization_id"])
    op.create_index("ix_mcp_servers_store_id", "mcp_servers", ["store_id"])
    op.create_index("ix_mcp_servers_deleted_at", "mcp_servers", ["deleted_at"])
    op.create_index(
        "uq_mcp_servers_org_store_name_active",
        "mcp_servers",
        [
            "organization_id",
            sa.text("COALESCE(store_id, '00000000-0000-0000-0000-000000000000'::uuid)"),
            "name",
        ],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "uq_mcp_servers_org_store_config_key_active",
        "mcp_servers",
        [
            "organization_id",
            sa.text("COALESCE(store_id, '00000000-0000-0000-0000-000000000000'::uuid)"),
            "config_key",
        ],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL AND config_key IS NOT NULL"),
    )

    op.create_table(
        "mcp_tools",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "server_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("mcp_servers.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "organization_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "store_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("stores.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "input_schema_json",
            postgresql.JSONB(),
            nullable=False,
            server_default="{}",
        ),
        sa.Column("output_schema_json", postgresql.JSONB(), nullable=True),
        sa.Column("schema_hash", sa.String(64), nullable=False),
        sa.Column(
            "discovered_classification", sa.String(32), nullable=False, server_default="write"
        ),
        sa.Column(
            "effective_classification", sa.String(32), nullable=False, server_default="write"
        ),
        sa.Column("classification_override_reason", sa.String(512), nullable=True),
        sa.Column("validation_status", sa.String(32), nullable=False, server_default="valid"),
        sa.Column("validation_error", sa.String(512), nullable=True),
        sa.Column(
            "approval_status", sa.String(32), nullable=False, server_default="pending_approval"
        ),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column(
            "action_policy_json",
            postgresql.JSONB(),
            nullable=False,
            server_default="{}",
        ),
        sa.Column(
            "approved_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_discovered_at", sa.DateTime(timezone=True), nullable=False),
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
            "discovered_classification IN ('read_only', 'write')",
            name="ck_mcp_tools_discovered_classification",
        ),
        sa.CheckConstraint(
            "effective_classification IN ('read_only', 'write')",
            name="ck_mcp_tools_effective_classification",
        ),
        sa.CheckConstraint(
            "validation_status IN ('valid', 'invalid_schema', 'unavailable')",
            name="ck_mcp_tools_validation_status",
        ),
        sa.CheckConstraint(
            "approval_status IN ('pending_approval', 'approved', 'rejected')",
            name="ck_mcp_tools_approval_status",
        ),
        sa.CheckConstraint(
            "NOT is_active OR (approval_status = 'approved' AND validation_status = 'valid')",
            name="ck_mcp_tools_active_requires_approved_valid",
        ),
        sa.ForeignKeyConstraint(
            ["server_id", "organization_id"],
            ["mcp_servers.id", "mcp_servers.organization_id"],
            ondelete="RESTRICT",
            name="fk_mcp_tools_server_org",
        ),
        sa.ForeignKeyConstraint(
            ["server_id", "organization_id", "store_id"],
            ["mcp_servers.id", "mcp_servers.organization_id", "mcp_servers.store_id"],
            ondelete="RESTRICT",
            name="fk_mcp_tools_server_org_store",
        ),
        sa.UniqueConstraint("server_id", "name", name="uq_mcp_tools_server_name"),
    )
    op.create_index("ix_mcp_tools_server_id", "mcp_tools", ["server_id"])
    op.create_index("ix_mcp_tools_organization_id", "mcp_tools", ["organization_id"])
    op.create_index("ix_mcp_tools_store_id", "mcp_tools", ["store_id"])
    op.create_index(
        "ix_mcp_tools_active_catalog",
        "mcp_tools",
        ["organization_id", "store_id", "approval_status", "is_active", "validation_status"],
    )


def downgrade() -> None:
    op.drop_index("ix_mcp_tools_active_catalog", table_name="mcp_tools")
    op.drop_index("ix_mcp_tools_store_id", table_name="mcp_tools")
    op.drop_index("ix_mcp_tools_organization_id", table_name="mcp_tools")
    op.drop_index("ix_mcp_tools_server_id", table_name="mcp_tools")
    op.drop_table("mcp_tools")

    op.drop_index("uq_mcp_servers_org_store_config_key_active", table_name="mcp_servers")
    op.drop_index("uq_mcp_servers_org_store_name_active", table_name="mcp_servers")
    op.drop_index("ix_mcp_servers_deleted_at", table_name="mcp_servers")
    op.drop_index("ix_mcp_servers_store_id", table_name="mcp_servers")
    op.drop_index("ix_mcp_servers_organization_id", table_name="mcp_servers")
    op.drop_table("mcp_servers")


"""Conversational Copilot tables (conversations, conversation_messages, h_approval_requests,
action_proposals, transfer_requests).

Revision ID: 0004_conversational_copilot
Revises: 0003_mcp_tool_registry
Create Date: 2026-12-17
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004_conversational_copilot"
down_revision: str | Sequence[str] | None = "0003_mcp_tool_registry"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "conversations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "organization_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("title", sa.String(200), nullable=False, server_default="New Conversation"),
        sa.Column("language", sa.String(16), nullable=False, server_default="en"),
        sa.Column("status", sa.String(32), nullable=False, server_default="active"),
        sa.Column("retention_expires_at", sa.DateTime(timezone=True), nullable=False),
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
            "status IN ('active', 'archived', 'deleted')",
            name="ck_conversations_status",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "store_id"],
            ["stores.organization_id", "stores.id"],
            ondelete="RESTRICT",
            name="fk_conversations_org_store",
        ),
    )
    op.create_index(
        "ix_conversations_user_scope",
        "conversations",
        ["organization_id", "store_id", "user_id", "status", "updated_at"],
    )
    op.create_index("ix_conversations_retention", "conversations", ["retention_expires_at"])

    op.create_table(
        "conversation_messages",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "conversation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("conversations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "organization_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("role", sa.String(32), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("intent", sa.String(32), nullable=True),
        sa.Column("evidence_json", postgresql.JSONB(), nullable=True),
        sa.Column("action_proposal_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("idempotency_key", sa.String(128), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "role IN ('user', 'assistant', 'system_notice')",
            name="ck_conversation_messages_role",
        ),
    )
    op.create_index(
        "ix_conversation_messages_conv_created",
        "conversation_messages",
        ["conversation_id", "created_at"],
    )
    op.create_index(
        "uq_conv_messages_conv_idem",
        "conversation_messages",
        ["conversation_id", "idempotency_key"],
        unique=True,
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
    )

    op.create_table(
        "h_approval_requests",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "organization_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("activity_code", sa.String(32), nullable=False),
        sa.Column("source_channel", sa.String(32), nullable=False),
        sa.Column("target_type", sa.String(64), nullable=False),
        sa.Column("target_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "requested_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("payload_json", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("idempotency_key", sa.String(128), nullable=False, unique=True),
        sa.Column("approval_status", sa.String(32), nullable=False, server_default="pending"),
        sa.Column("execution_status", sa.String(32), nullable=False, server_default="not_started"),
        sa.Column(
            "decided_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("decision_reason", sa.Text(), nullable=True),
        sa.Column("decision_evidence_json", postgresql.JSONB(), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("executed_at", sa.DateTime(timezone=True), nullable=True),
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
            "approval_status IN ('pending', 'approved', 'rejected', 'expired', 'cancelled')",
            name="ck_h_approvals_approval_status",
        ),
        sa.CheckConstraint(
            "execution_status IN ('not_started', 'executing', 'completed', "
            "'failed', 'blocked', 'reconciliation_required')",
            name="ck_h_approvals_execution_status",
        ),
        sa.CheckConstraint(
            "execution_status = 'not_started' OR approval_status = 'approved'",
            name="ck_h_approvals_exec_requires_approved",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "store_id"],
            ["stores.organization_id", "stores.id"],
            ondelete="RESTRICT",
            name="fk_h_approvals_org_store",
        ),
    )
    op.create_index(
        "ix_h_approvals_scope_status",
        "h_approval_requests",
        ["organization_id", "store_id", "approval_status", "execution_status"],
    )

    op.create_table(
        "action_proposals",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "conversation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("conversations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "message_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("conversation_messages.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "organization_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "proposed_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("tool_source", sa.String(32), nullable=False),
        sa.Column("tool_identifier", sa.String(200), nullable=False),
        sa.Column(
            "mcp_tool_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("mcp_tools.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "validated_arguments_json",
            postgresql.JSONB(),
            nullable=False,
            server_default="{}",
        ),
        sa.Column("impact_summary", sa.Text(), nullable=False),
        sa.Column(
            "requires_h_approval",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
        sa.Column(
            "h_approval_request_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("h_approval_requests.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("idempotency_key", sa.String(128), nullable=False, unique=True),
        sa.Column(
            "status",
            sa.String(32),
            nullable=False,
            server_default="pending_confirmation",
        ),
        sa.Column(
            "decided_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("decision_reason", sa.Text(), nullable=True),
        sa.Column("verification_evidence_json", postgresql.JSONB(), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("executing_started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "tool_source IN ('simulated_adapter', 'mcp_tool')",
            name="ck_action_proposals_tool_source",
        ),
        sa.CheckConstraint(
            "status IN ('pending_confirmation', 'awaiting_h_approval', 'executing', "
            "'completed', 'rejected', 'expired', 'failed', 'blocked', 'reconciliation_required')",
            name="ck_action_proposals_status",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "store_id"],
            ["stores.organization_id", "stores.id"],
            ondelete="RESTRICT",
            name="fk_action_proposals_org_store",
        ),
    )
    op.create_index(
        "ix_action_proposals_conv_status",
        "action_proposals",
        ["conversation_id", "status"],
    )
    op.create_index(
        "ix_action_proposals_user_status",
        "action_proposals",
        ["proposed_by_user_id", "status", "expires_at"],
    )

    op.create_table(
        "transfer_requests",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "store_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("stores.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("transfer_ref", sa.String(64), nullable=False),
        sa.Column("from_warehouse_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("to_warehouse_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("sku_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("requested_quantity", sa.Integer(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column(
            "requested_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("status", sa.String(32), nullable=False, server_default="pending"),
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
        sa.CheckConstraint("requested_quantity > 0", name="ck_transfer_req_qty_positive"),
        sa.CheckConstraint(
            "status IN ('pending', 'approved', 'rejected', 'executed', 'cancelled')",
            name="ck_transfer_req_status",
        ),
        sa.CheckConstraint(
            "from_warehouse_id <> to_warehouse_id",
            name="ck_transfer_req_distinct_warehouses",
        ),
        sa.UniqueConstraint("store_id", "transfer_ref", name="uq_transfer_req_store_ref"),
        sa.ForeignKeyConstraint(
            ["store_id", "from_warehouse_id"],
            ["warehouses.store_id", "warehouses.id"],
            ondelete="RESTRICT",
            name="fk_transfer_req_from_wh",
        ),
        sa.ForeignKeyConstraint(
            ["store_id", "to_warehouse_id"],
            ["warehouses.store_id", "warehouses.id"],
            ondelete="RESTRICT",
            name="fk_transfer_req_to_wh",
        ),
        sa.ForeignKeyConstraint(
            ["store_id", "sku_id"],
            ["skus.store_id", "skus.id"],
            ondelete="RESTRICT",
            name="fk_transfer_req_store_sku",
        ),
    )


def downgrade() -> None:
    op.drop_table("transfer_requests")
    op.drop_index("ix_action_proposals_user_status", table_name="action_proposals")
    op.drop_index("ix_action_proposals_conv_status", table_name="action_proposals")
    op.drop_table("action_proposals")
    op.drop_index("ix_h_approvals_scope_status", table_name="h_approval_requests")
    op.drop_table("h_approval_requests")
    op.drop_index("uq_conv_messages_conv_idem", table_name="conversation_messages")
    op.drop_index("ix_conversation_messages_conv_created", table_name="conversation_messages")
    op.drop_table("conversation_messages")
    op.drop_index("ix_conversations_retention", table_name="conversations")
    op.drop_index("ix_conversations_user_scope", table_name="conversations")
    op.drop_table("conversations")


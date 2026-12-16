"""Grant app_runtime privileges on Features 003-007 and 009 tables.

Revision ID: 0008_runtime_grants
Revises: 0007_manager_store_memory
Create Date: 2026-12-18 09:30:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0008_runtime_grants"
down_revision: str | None = "0007_manager_store_memory"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLES: tuple[str, ...] = (
    "mcp_servers",
    "mcp_tools",
    "conversations",
    "conversation_messages",
    "h_approval_requests",
    "action_proposals",
    "transfer_requests",
    "monitoring_states",
    "monitoring_runs",
    "monitoring_findings",
    "autonomous_execution_states",
    "autonomous_execution_jobs",
    "simulated_notifications",
    "store_memories",
)


def upgrade() -> None:
    tables_sql = ", ".join(_TABLES)
    op.execute(
        f"""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_runtime') THEN
                GRANT SELECT, INSERT, UPDATE, DELETE ON {tables_sql} TO app_runtime;
            END IF;
        END
        $$;
        """
    )


def downgrade() -> None:
    tables_sql = ", ".join(_TABLES)
    op.execute(
        f"""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_runtime') THEN
                REVOKE SELECT, INSERT, UPDATE, DELETE ON {tables_sql} FROM app_runtime;
            END IF;
        END
        $$;
        """
    )


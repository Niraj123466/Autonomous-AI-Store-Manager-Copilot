"""Manager & Store Memory table (Feature 009)."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0007_manager_store_memory"
down_revision: str | None = "0006_autonomous_execution"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "store_memories",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "organization_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "category",
            sa.String(length=64),
            nullable=False,
            server_default="operational_note",
        ),
        sa.Column("title", sa.String(length=160), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column(
            "is_active",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
        sa.Column(
            "created_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "updated_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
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
        sa.ForeignKeyConstraint(
            ["organization_id", "store_id"],
            ["stores.organization_id", "stores.id"],
            ondelete="RESTRICT",
            name="fk_store_memories_org_store",
        ),
        sa.CheckConstraint(
            "length(btrim(category)) > 0",
            name="ck_store_memories_category_nonempty",
        ),
        sa.CheckConstraint(
            "length(btrim(title)) > 0",
            name="ck_store_memories_title_nonempty",
        ),
        sa.CheckConstraint(
            "length(btrim(content)) > 0",
            name="ck_store_memories_content_nonempty",
        ),
    )
    op.create_index(
        "ix_store_memories_org_store_active",
        "store_memories",
        ["organization_id", "store_id", "is_active", "updated_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_store_memories_org_store_active", table_name="store_memories")
    op.drop_table("store_memories")


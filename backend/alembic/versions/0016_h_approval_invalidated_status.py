"""Allow 'invalidated' status on h_approval_requests for cryptographic binding.

Revision ID: 0016_h_approval_invalidated
Revises: 0015_capability_registry_schema
Create Date: 2026-12-20 18:35:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0016_h_approval_invalidated"
down_revision: str | Sequence[str] | None = "0015_capability_registry_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint(
        "ck_h_approvals_approval_status", "h_approval_requests", type_="check"
    )
    op.create_check_constraint(
        "ck_h_approvals_approval_status",
        "h_approval_requests",
        "approval_status IN ('pending', 'approved', 'rejected', 'expired', 'cancelled', 'invalidated')",
    )


def downgrade() -> None:
    op.execute(
        "UPDATE public.h_approval_requests "
        "SET approval_status = 'cancelled' "
        "WHERE approval_status = 'invalidated';"
    )
    op.drop_constraint(
        "ck_h_approvals_approval_status", "h_approval_requests", type_="check"
    )
    op.create_check_constraint(
        "ck_h_approvals_approval_status",
        "h_approval_requests",
        "approval_status IN ('pending', 'approved', 'rejected', 'expired', 'cancelled')",
    )


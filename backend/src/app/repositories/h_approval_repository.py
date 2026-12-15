"""Repository for reusable HApprovalRequest persistence and atomic claims (T011)."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import Select, select, update
from sqlalchemy.orm import Session

from app.models.h_approval_request import HApprovalRequest


class HApprovalRepository:
    """Tenant-scoped data access for formal H-type approval requests."""

    def create(self, db: Session, approval: HApprovalRequest) -> HApprovalRequest:
        db.add(approval)
        db.flush()
        return approval

    def get_by_id(
        self,
        db: Session,
        approval_id: uuid.UUID,
        *,
        organization_id: uuid.UUID,
        store_id: uuid.UUID | None = None,
    ) -> HApprovalRequest | None:
        stmt = select(HApprovalRequest).where(
            HApprovalRequest.id == approval_id,
            HApprovalRequest.organization_id == organization_id,
        )
        if store_id is not None:
            stmt = stmt.where(HApprovalRequest.store_id == store_id)
        return db.scalar(stmt)

    def list_approvals(
        self,
        db: Session,
        *,
        organization_id: uuid.UUID,
        store_id: uuid.UUID | None = None,
        approval_status: str | None = None,
        execution_status: str | None = None,
        activity_code: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[HApprovalRequest]:
        stmt: Select[tuple[HApprovalRequest]] = (
            select(HApprovalRequest)
            .where(HApprovalRequest.organization_id == organization_id)
            .order_by(HApprovalRequest.created_at.desc())
        )
        if store_id is not None:
            stmt = stmt.where(HApprovalRequest.store_id == store_id)
        if approval_status is not None:
            stmt = stmt.where(HApprovalRequest.approval_status == approval_status)
        if execution_status is not None:
            stmt = stmt.where(HApprovalRequest.execution_status == execution_status)
        if activity_code is not None:
            stmt = stmt.where(HApprovalRequest.activity_code == activity_code)
        stmt = stmt.limit(limit).offset(offset)
        return list(db.scalars(stmt).all())

    def atomic_claim_approval(
        self,
        db: Session,
        *,
        approval_id: uuid.UUID,
        organization_id: uuid.UUID,
        store_id: uuid.UUID | None = None,
        decided_by_user_id: uuid.UUID,
        decision_reason: str | None = None,
        now: datetime | None = None,
    ) -> HApprovalRequest | None:
        """Atomically approve a pending HApprovalRequest before execution starts."""
        ts = now or datetime.now(UTC)
        stmt = (
            update(HApprovalRequest)
            .where(
                HApprovalRequest.id == approval_id,
                HApprovalRequest.organization_id == organization_id,
                HApprovalRequest.approval_status == "pending",
                HApprovalRequest.expires_at > ts,
            )
            .values(
                approval_status="approved",
                decided_by_user_id=decided_by_user_id,
                decision_reason=decision_reason,
                decided_at=ts,
                updated_at=ts,
            )
            .returning(HApprovalRequest)
        )
        if store_id is not None:
            stmt = stmt.where(HApprovalRequest.store_id == store_id)
        claimed = db.scalar(stmt)
        db.flush()
        return claimed

    def atomic_claim_execution(
        self,
        db: Session,
        *,
        approval_id: uuid.UUID,
        organization_id: uuid.UUID,
        now: datetime | None = None,
    ) -> HApprovalRequest | None:
        """Atomically claim an already-approved HApprovalRequest for execution/recovery."""
        ts = now or datetime.now(UTC)
        stmt = (
            update(HApprovalRequest)
            .where(
                HApprovalRequest.id == approval_id,
                HApprovalRequest.organization_id == organization_id,
                HApprovalRequest.approval_status == "approved",
                HApprovalRequest.execution_status.in_(
                    ("not_started", "failed", "reconciliation_required")
                ),
            )
            .values(
                execution_status="executing",
                updated_at=ts,
            )
            .returning(HApprovalRequest)
        )
        claimed = db.scalar(stmt)
        db.flush()
        return claimed


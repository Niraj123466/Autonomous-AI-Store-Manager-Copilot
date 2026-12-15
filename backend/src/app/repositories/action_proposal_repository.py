"""Repository for ActionProposal persistence, atomic claims, and reconciliation (T010)."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models.action_proposal import ActionProposal


class ActionProposalRepository:
    """Tenant-scoped data access for chat-initiated ActionProposals."""

    def create(self, db: Session, proposal: ActionProposal) -> ActionProposal:
        db.add(proposal)
        db.flush()
        return proposal

    def get_by_id(
        self,
        db: Session,
        proposal_id: uuid.UUID,
        *,
        organization_id: uuid.UUID,
        store_id: uuid.UUID | None = None,
    ) -> ActionProposal | None:
        stmt = select(ActionProposal).where(
            ActionProposal.id == proposal_id,
            ActionProposal.organization_id == organization_id,
        )
        if store_id is not None:
            stmt = stmt.where(ActionProposal.store_id == store_id)
        return db.scalar(stmt)

    def get_by_idempotency_key(
        self,
        db: Session,
        idempotency_key: str,
        *,
        organization_id: uuid.UUID,
    ) -> ActionProposal | None:
        stmt = select(ActionProposal).where(
            ActionProposal.idempotency_key == idempotency_key,
            ActionProposal.organization_id == organization_id,
        )
        return db.scalar(stmt)

    def list_for_conversation(
        self,
        db: Session,
        *,
        conversation_id: uuid.UUID,
        organization_id: uuid.UUID,
    ) -> list[ActionProposal]:
        stmt = (
            select(ActionProposal)
            .where(
                ActionProposal.conversation_id == conversation_id,
                ActionProposal.organization_id == organization_id,
            )
            .order_by(ActionProposal.created_at.asc())
        )
        return list(db.scalars(stmt).all())

    def atomic_claim_for_execution(
        self,
        db: Session,
        *,
        proposal_id: uuid.UUID,
        organization_id: uuid.UUID,
        proposed_by_user_id: uuid.UUID,
        now: datetime | None = None,
    ) -> ActionProposal | None:
        """Atomically claim a non-H pending_confirmation proposal for execution."""
        ts = now or datetime.now(UTC)
        stmt = (
            update(ActionProposal)
            .where(
                ActionProposal.id == proposal_id,
                ActionProposal.organization_id == organization_id,
                ActionProposal.proposed_by_user_id == proposed_by_user_id,
                ActionProposal.requires_h_approval.is_(False),
                ActionProposal.status == "pending_confirmation",
                ActionProposal.expires_at > ts,
            )
            .values(
                status="executing",
                decided_by_user_id=proposed_by_user_id,
                confirmed_at=ts,
                executing_started_at=ts,
            )
            .returning(ActionProposal)
        )
        claimed = db.scalar(stmt)
        db.flush()
        return claimed

    def atomic_claim_for_h_approval(
        self,
        db: Session,
        *,
        proposal_id: uuid.UUID,
        organization_id: uuid.UUID,
        proposed_by_user_id: uuid.UUID,
        now: datetime | None = None,
    ) -> ActionProposal | None:
        """Atomically claim an H-type pending_confirmation proposal -> awaiting_h_approval."""
        ts = now or datetime.now(UTC)
        stmt = (
            update(ActionProposal)
            .where(
                ActionProposal.id == proposal_id,
                ActionProposal.organization_id == organization_id,
                ActionProposal.proposed_by_user_id == proposed_by_user_id,
                ActionProposal.requires_h_approval.is_(True),
                ActionProposal.status == "pending_confirmation",
                ActionProposal.expires_at > ts,
            )
            .values(
                status="awaiting_h_approval",
                decided_by_user_id=proposed_by_user_id,
                confirmed_at=ts,
            )
            .returning(ActionProposal)
        )
        claimed = db.scalar(stmt)
        db.flush()
        return claimed

    def mark_expired_if_past(
        self,
        db: Session,
        *,
        proposal_id: uuid.UUID,
        organization_id: uuid.UUID,
        now: datetime | None = None,
    ) -> ActionProposal | None:
        ts = now or datetime.now(UTC)
        stmt = (
            update(ActionProposal)
            .where(
                ActionProposal.id == proposal_id,
                ActionProposal.organization_id == organization_id,
                ActionProposal.status == "pending_confirmation",
                ActionProposal.expires_at <= ts,
            )
            .values(status="expired")
            .returning(ActionProposal)
        )
        expired = db.scalar(stmt)
        db.flush()
        return expired

    def list_requiring_reconciliation(
        self,
        db: Session,
        *,
        organization_id: uuid.UUID,
        store_id: uuid.UUID | None = None,
    ) -> list[ActionProposal]:
        stmt = (
            select(ActionProposal)
            .where(
                ActionProposal.organization_id == organization_id,
                ActionProposal.status.in_(("executing", "reconciliation_required")),
            )
            .order_by(ActionProposal.created_at.asc())
        )
        if store_id is not None:
            stmt = stmt.where(ActionProposal.store_id == store_id)
        return list(db.scalars(stmt).all())


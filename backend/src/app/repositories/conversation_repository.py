"""Repository for Conversation and ConversationMessage persistence (T009)."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import Select, case, delete, exists, select, update
from sqlalchemy.orm import Session

from app.models.action_proposal import ActionProposal
from app.models.conversation import Conversation, ConversationMessage

_ACTIVE_PROPOSAL_STATUSES = (
    "pending_confirmation",
    "awaiting_h_approval",
    "executing",
    "reconciliation_required",
)


class ConversationRepository:
    """Tenant- and user-scoped data access for conversations and messages."""

    def create(self, db: Session, conversation: Conversation) -> Conversation:
        db.add(conversation)
        db.flush()
        return conversation

    def get_by_id(
        self,
        db: Session,
        conversation_id: uuid.UUID,
        *,
        organization_id: uuid.UUID,
        user_id: uuid.UUID | None = None,
        store_id: uuid.UUID | None = None,
        include_deleted: bool = False,
    ) -> Conversation | None:
        stmt = select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.organization_id == organization_id,
        )
        if user_id is not None:
            stmt = stmt.where(Conversation.user_id == user_id)
        if store_id is not None:
            stmt = stmt.where(Conversation.store_id == store_id)
        if not include_deleted:
            stmt = stmt.where(Conversation.deleted_at.is_(None), Conversation.status != "deleted")
        return db.scalar(stmt)

    def list_conversations(
        self,
        db: Session,
        *,
        organization_id: uuid.UUID,
        user_id: uuid.UUID | None = None,
        store_id: uuid.UUID | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[Conversation]:
        stmt: Select[tuple[Conversation]] = (
            select(Conversation)
            .where(
                Conversation.organization_id == organization_id,
                Conversation.deleted_at.is_(None),
                Conversation.status != "deleted",
            )
            .order_by(Conversation.updated_at.desc())
        )
        if user_id is not None:
            stmt = stmt.where(Conversation.user_id == user_id)
        if store_id is not None:
            stmt = stmt.where(Conversation.store_id == store_id)
        stmt = stmt.limit(limit).offset(offset)
        return list(db.scalars(stmt).all())

    def soft_delete(
        self,
        db: Session,
        conversation: Conversation,
        *,
        now: datetime | None = None,
    ) -> Conversation:
        ts = now or datetime.now(UTC)
        conversation.status = "deleted"
        conversation.deleted_at = ts
        conversation.updated_at = ts
        db.flush()
        return conversation

    def add_message(self, db: Session, message: ConversationMessage) -> ConversationMessage:
        db.add(message)
        db.flush()
        return message

    def get_message_by_idempotency_key(
        self,
        db: Session,
        *,
        conversation_id: uuid.UUID,
        organization_id: uuid.UUID,
        idempotency_key: str,
    ) -> ConversationMessage | None:
        stmt = select(ConversationMessage).where(
            ConversationMessage.conversation_id == conversation_id,
            ConversationMessage.organization_id == organization_id,
            ConversationMessage.idempotency_key == idempotency_key,
        )
        return db.scalar(stmt)

    def list_messages(
        self,
        db: Session,
        *,
        conversation_id: uuid.UUID,
        organization_id: uuid.UUID,
        limit: int = 50,
    ) -> list[ConversationMessage]:
        role_desc_order = case(
            (ConversationMessage.role == "assistant", 0),
            (ConversationMessage.role == "system", 1),
            else_=2,
        )
        stmt = (
            select(ConversationMessage)
            .where(
                ConversationMessage.conversation_id == conversation_id,
                ConversationMessage.organization_id == organization_id,
            )
            .order_by(
                ConversationMessage.created_at.desc(),
                role_desc_order.asc(),
                ConversationMessage.id.desc(),
            )
            .limit(limit)
        )
        rows = list(db.scalars(stmt).all())
        rows.reverse()
        return rows

    def touch_updated_at(
        self,
        db: Session,
        conversation_id: uuid.UUID,
        *,
        organization_id: uuid.UUID,
        now: datetime | None = None,
    ) -> None:
        ts = now or datetime.now(UTC)
        db.execute(
            update(Conversation)
            .where(
                Conversation.id == conversation_id,
                Conversation.organization_id == organization_id,
            )
            .values(updated_at=ts)
        )
        db.flush()

    def purge_expired(
        self,
        db: Session,
        *,
        now: datetime | None = None,
        organization_id: uuid.UUID | None = None,
    ) -> int:
        """Delete expired conversations that have no active in-flight ActionProposals.

        Never touches AuditLog entries.
        """
        ts = now or datetime.now(UTC)
        active_proposal_exists = exists().where(
            ActionProposal.conversation_id == Conversation.id,
            ActionProposal.status.in_(_ACTIVE_PROPOSAL_STATUSES),
        )
        stmt = delete(Conversation).where(
            Conversation.retention_expires_at <= ts,
            ~active_proposal_exists,
        )
        if organization_id is not None:
            stmt = stmt.where(Conversation.organization_id == organization_id)
        result = db.execute(stmt)
        db.flush()
        rowcount: int = getattr(result, "rowcount", 0) or 0
        return rowcount


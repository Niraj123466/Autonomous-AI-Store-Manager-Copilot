"""Scope-enforced repository for StoreMemory records (Feature 009)."""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.store_memory import StoreMemory


class StoreMemoryRepository:
    """Data-access layer for store-scoped operational memory records."""

    def list_memories(
        self,
        db: Session,
        *,
        organization_id: uuid.UUID,
        store_id: uuid.UUID | None = None,
        category: str | None = None,
        include_inactive: bool = False,
        limit: int = 50,
    ) -> list[StoreMemory]:
        stmt = select(StoreMemory).where(StoreMemory.organization_id == organization_id)
        if store_id is not None:
            stmt = stmt.where(StoreMemory.store_id == store_id)
        if category is not None:
            stmt = stmt.where(StoreMemory.category == category)
        if not include_inactive:
            stmt = stmt.where(StoreMemory.is_active.is_(True))
        stmt = stmt.order_by(StoreMemory.updated_at.desc(), StoreMemory.created_at.desc()).limit(
            limit
        )
        return list(db.scalars(stmt).all())

    def get_by_id(
        self,
        db: Session,
        *,
        memory_id: uuid.UUID,
        organization_id: uuid.UUID,
    ) -> StoreMemory | None:
        return db.scalar(
            select(StoreMemory).where(
                StoreMemory.id == memory_id,
                StoreMemory.organization_id == organization_id,
            )
        )

    def create(self, db: Session, memory: StoreMemory) -> StoreMemory:
        db.add(memory)
        db.flush()
        db.refresh(memory)
        return memory

    def update(self, db: Session, memory: StoreMemory) -> StoreMemory:
        db.add(memory)
        db.flush()
        db.refresh(memory)
        return memory

    def delete(self, db: Session, memory: StoreMemory) -> None:
        db.delete(memory)
        db.flush()


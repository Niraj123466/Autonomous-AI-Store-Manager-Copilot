"""Service layer for Feature 009 Manager & Store Memory."""

import json
import re
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.exceptions import (
    MemoryForbiddenError,
    MemoryNotFoundError,
    MemoryValidationError,
)
from app.core.deps import AuthenticatedContext
from app.models.store import Store
from app.models.store_memory import StoreMemory
from app.repositories.store_memory_repository import StoreMemoryRepository
from app.schemas.memory import StoreMemoryCreate, StoreMemoryUpdate
from app.services import audit_service

MAX_RETRIEVED_STORE_MEMORIES = 5
MAX_MEMORY_CONTEXT_CHARS = 4000
_STOPWORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "that",
        "this",
        "from",
        "what",
        "when",
        "where",
        "which",
        "about",
        "have",
        "has",
        "had",
        "are",
        "was",
        "were",
        "will",
        "can",
        "could",
        "should",
        "would",
        "how",
        "our",
        "store",
        "please",
    }
)
_TOKEN_RE = re.compile(r"[a-z0-9]{3,}")


def tokenize_query(text: str) -> set[str]:
    """Extract normalized lowercase tokens for deterministic keyword matching."""
    return {t for t in _TOKEN_RE.findall(text.lower()) if t not in _STOPWORDS}


def score_store_memory(memory: StoreMemory, query_tokens: set[str]) -> int:
    """Compute deterministic keyword-overlap score for a StoreMemory record."""
    if not query_tokens:
        return 0
    haystack = f"{memory.category} {memory.title} {memory.content}".lower()
    memory_tokens = set(_TOKEN_RE.findall(haystack))
    return len(query_tokens & memory_tokens)


class MemoryService:
    """Business logic, RBAC, auditing, and deterministic retrieval for Feature 009."""

    def __init__(self, *, repo: StoreMemoryRepository | None = None) -> None:
        self._repo = repo or StoreMemoryRepository()

    @staticmethod
    def get_own_preferences(ctx: AuthenticatedContext) -> dict[str, Any]:
        """Return only the authenticated user's own personal preferences."""
        return dict(ctx.user.preferences_json)

    @staticmethod
    def update_own_preferences(
        db: Session,
        ctx: AuthenticatedContext,
        preferences: dict[str, Any],
    ) -> dict[str, Any]:
        """Update only the authenticated user's own personal preferences."""
        if len(json.dumps(preferences, default=str)) > MAX_MEMORY_CONTEXT_CHARS:
            raise MemoryValidationError("Preferences payload exceeds maximum allowed size.")
        ctx.user.preferences_json = dict(preferences)
        db.commit()
        db.refresh(ctx.user)
        return dict(ctx.user.preferences_json)

    def _audit_denied(
        self,
        db: Session,
        ctx: AuthenticatedContext,
        *,
        target_id: str,
        reason: str,
    ) -> None:
        audit_service.record_event(
            db,
            event_type="authz.denied",
            outcome="denied",
            visibility_scope="admin_only",
            organization_id=ctx.organization_id,
            store_id=ctx.store_id,
            actor_user_id=ctx.user_id,
            actor_role=ctx.role,
            target_type="store_memory",
            target_id=target_id,
            details={"reason": reason},
        )
        db.commit()

    def _resolve_target_store_id(
        self,
        db: Session,
        ctx: AuthenticatedContext,
        requested_store_id: uuid.UUID | None,
        *,
        require_store_for_admin: bool,
    ) -> uuid.UUID | None:
        if ctx.role != "Administrator":
            if requested_store_id is not None and requested_store_id != ctx.store_id:
                self._audit_denied(
                    db,
                    ctx,
                    target_id=str(requested_store_id),
                    reason="cross_store_memory_access_denied",
                )
                raise MemoryForbiddenError(
                    "Managers can only access memory for their assigned store."
                )
            if ctx.store_id is None:
                raise MemoryForbiddenError("Manager account is not assigned to a store.")
            return ctx.store_id

        target_store_id = requested_store_id or ctx.store_id
        if target_store_id is None:
            if require_store_for_admin:
                raise MemoryValidationError(
                    "store_id is required when Administrator has no assigned store."
                )
            return None

        store = db.scalar(
            select(Store).where(
                Store.id == target_store_id,
                Store.organization_id == ctx.organization_id,
            )
        )
        if store is None:
            self._audit_denied(
                db,
                ctx,
                target_id=str(target_store_id),
                reason="cross_org_or_missing_store",
            )
            raise MemoryNotFoundError("Target store not found in organization.")
        return target_store_id

    def _get_authorized_memory(
        self,
        db: Session,
        ctx: AuthenticatedContext,
        memory_id: uuid.UUID,
    ) -> StoreMemory:
        memory = self._repo.get_by_id(db, memory_id=memory_id, organization_id=ctx.organization_id)
        if memory is None:
            raise MemoryNotFoundError("Store memory record not found.")
        if ctx.role != "Administrator" and memory.store_id != ctx.store_id:
            self._audit_denied(
                db,
                ctx,
                target_id=str(memory_id),
                reason="cross_store_memory_access_denied",
            )
            raise MemoryForbiddenError("Managers can only access memory for their assigned store.")
        return memory

    def list_store_memories(
        self,
        db: Session,
        ctx: AuthenticatedContext,
        *,
        store_id: uuid.UUID | None = None,
        category: str | None = None,
        include_inactive: bool = False,
        limit: int = 50,
    ) -> list[StoreMemory]:
        target_store_id = self._resolve_target_store_id(
            db, ctx, store_id, require_store_for_admin=False
        )
        bounded_limit = max(1, min(limit, 100))
        return self._repo.list_memories(
            db,
            organization_id=ctx.organization_id,
            store_id=target_store_id,
            category=category.strip() if category else None,
            include_inactive=include_inactive,
            limit=bounded_limit,
        )

    def get_store_memory(
        self,
        db: Session,
        ctx: AuthenticatedContext,
        memory_id: uuid.UUID,
    ) -> StoreMemory:
        return self._get_authorized_memory(db, ctx, memory_id)

    def create_store_memory(
        self,
        db: Session,
        ctx: AuthenticatedContext,
        payload: StoreMemoryCreate,
    ) -> StoreMemory:
        target_store_id = self._resolve_target_store_id(
            db, ctx, payload.store_id, require_store_for_admin=True
        )
        assert target_store_id is not None
        memory = StoreMemory(
            organization_id=ctx.organization_id,
            store_id=target_store_id,
            category=payload.category,
            title=payload.title,
            content=payload.content,
            is_active=payload.is_active,
            created_by_user_id=ctx.user_id,
            updated_by_user_id=ctx.user_id,
        )
        created = self._repo.create(db, memory)
        audit_service.record_event(
            db,
            event_type="store_memory.created",
            outcome="success",
            visibility_scope="store_scoped",
            organization_id=ctx.organization_id,
            store_id=created.store_id,
            actor_user_id=ctx.user_id,
            actor_role=ctx.role,
            target_type="store_memory",
            target_id=str(created.id),
            details={"category": created.category, "title": created.title},
        )
        db.commit()
        db.refresh(created)
        return created

    def update_store_memory(
        self,
        db: Session,
        ctx: AuthenticatedContext,
        memory_id: uuid.UUID,
        payload: StoreMemoryUpdate,
    ) -> StoreMemory:
        memory = self._get_authorized_memory(db, ctx, memory_id)
        if payload.category is not None:
            memory.category = payload.category
        if payload.title is not None:
            memory.title = payload.title
        if payload.content is not None:
            memory.content = payload.content
        if payload.is_active is not None:
            memory.is_active = payload.is_active
        memory.updated_by_user_id = ctx.user_id

        updated = self._repo.update(db, memory)
        audit_service.record_event(
            db,
            event_type="store_memory.updated",
            outcome="success",
            visibility_scope="store_scoped",
            organization_id=ctx.organization_id,
            store_id=updated.store_id,
            actor_user_id=ctx.user_id,
            actor_role=ctx.role,
            target_type="store_memory",
            target_id=str(updated.id),
            details={"category": updated.category, "is_active": updated.is_active},
        )
        db.commit()
        db.refresh(updated)
        return updated

    def delete_store_memory(
        self,
        db: Session,
        ctx: AuthenticatedContext,
        memory_id: uuid.UUID,
    ) -> None:
        memory = self._get_authorized_memory(db, ctx, memory_id)
        target_store_id = memory.store_id
        target_title = memory.title
        self._repo.delete(db, memory)
        audit_service.record_event(
            db,
            event_type="store_memory.deleted",
            outcome="success",
            visibility_scope="store_scoped",
            organization_id=ctx.organization_id,
            store_id=target_store_id,
            actor_user_id=ctx.user_id,
            actor_role=ctx.role,
            target_type="store_memory",
            target_id=str(memory_id),
            details={"title": target_title},
        )
        db.commit()

    def retrieve_copilot_memory_context(
        self,
        db: Session,
        *,
        ctx: AuthenticatedContext,
        store_id: uuid.UUID | None,
        query_text: str,
        limit: int = MAX_RETRIEVED_STORE_MEMORIES,
    ) -> dict[str, Any]:
        """Build bounded, deterministic memory context for a single Copilot turn."""
        prefs = dict(ctx.user.preferences_json) if ctx.user.preferences_json else {}
        selected_memories: list[dict[str, str]] = []

        if store_id is not None:
            candidates = self._repo.list_memories(
                db,
                organization_id=ctx.organization_id,
                store_id=store_id,
                include_inactive=False,
                limit=50,
            )
            query_tokens = tokenize_query(query_text)
            ranked = sorted(
                candidates,
                key=lambda m: (score_store_memory(m, query_tokens), m.updated_at),
                reverse=True,
            )
            for mem in ranked[:limit]:
                selected_memories.append(
                    {
                        "category": mem.category,
                        "title": mem.title,
                        "content": mem.content,
                    }
                )

        if not prefs and not selected_memories:
            return {}

        context: dict[str, Any] = {}
        if prefs:
            context["manager_preferences"] = prefs
        if selected_memories:
            context["store_memories"] = selected_memories

        # Enforce bounded size so memory never crowds out live operational context
        while len(json.dumps(context, default=str)) > MAX_MEMORY_CONTEXT_CHARS:
            if selected_memories:
                selected_memories.pop()
                if not selected_memories:
                    context.pop("store_memories", None)
            else:
                break
        return context

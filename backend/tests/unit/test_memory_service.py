"""Unit tests for Feature 009 MemoryService deterministic scoring and bounding."""

import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock

from app.core.deps import AuthenticatedContext
from app.models.session import UserSession
from app.models.store_memory import StoreMemory
from app.models.user import User
from app.services.memory_service import (
    MAX_MEMORY_CONTEXT_CHARS,
    MemoryService,
    score_store_memory,
    tokenize_query,
)


def _make_ctx(*, preferences: dict[str, object] | None = None) -> AuthenticatedContext:
    org_id = uuid.uuid4()
    store_id = uuid.uuid4()
    user = User(
        id=uuid.uuid4(),
        organization_id=org_id,
        store_id=store_id,
        email="mgr@example.com",
        full_name="Test Manager",
        password_hash="hashed",
        role="Manager",
        is_active=True,
        preferences_json=preferences or {},
    )
    sess = UserSession(
        id=uuid.uuid4(),
        user_id=user.id,
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    return AuthenticatedContext(user=user, session=sess)


def _make_memory(
    *,
    org_id: uuid.UUID,
    store_id: uuid.UUID,
    title: str,
    content: str,
    category: str = "operational_note",
    minutes_ago: int = 0,
) -> StoreMemory:
    now = datetime.now(UTC) - timedelta(minutes=minutes_ago)
    return StoreMemory(
        id=uuid.uuid4(),
        organization_id=org_id,
        store_id=store_id,
        category=category,
        title=title,
        content=content,
        is_active=True,
        created_at=now,
        updated_at=now,
    )


def test_tokenize_query_filters_stopwords_and_short_tokens() -> None:
    tokens = tokenize_query("What is the dairy delivery window for our store?")
    assert "dairy" in tokens
    assert "delivery" in tokens
    assert "window" in tokens
    assert "the" not in tokens
    assert "store" not in tokens


def test_retrieve_copilot_memory_context_ranks_by_keyword_overlap_and_bounds() -> None:
    ctx = _make_ctx(preferences={"response_style": "concise_bullets"})
    repo = MagicMock()
    assert ctx.store_id is not None

    m_low = _make_memory(
        org_id=ctx.organization_id,
        store_id=ctx.store_id,
        title="Breakroom schedule",
        content="Cleaning happens at 18:00.",
        minutes_ago=1,
    )
    m_high = _make_memory(
        org_id=ctx.organization_id,
        store_id=ctx.store_id,
        category="delivery",
        title="Dairy dock hours",
        content="Dairy deliveries arrive at the rear dock before 06:00.",
        minutes_ago=60,
    )
    repo.list_memories.return_value = [m_low, m_high]

    svc = MemoryService(repo=repo)
    context = svc.retrieve_copilot_memory_context(
        MagicMock(),
        ctx=ctx,
        store_id=ctx.store_id,
        query_text="When do dairy deliveries arrive?",
    )

    assert context["manager_preferences"] == {"response_style": "concise_bullets"}
    assert len(context["store_memories"]) == 2
    assert context["store_memories"][0]["title"] == "Dairy dock hours"


def test_retrieve_copilot_memory_context_enforces_limit_and_char_budget() -> None:
    ctx = _make_ctx(preferences={"style": "short"})
    assert ctx.store_id is not None
    memories = [
        _make_memory(
            org_id=ctx.organization_id,
            store_id=ctx.store_id,
            title=f"Note {idx}",
            content="X" * 1200,
            minutes_ago=idx,
        )
        for idx in range(6)
    ]
    repo = MagicMock()
    repo.list_memories.return_value = memories

    svc = MemoryService(repo=repo)
    context = svc.retrieve_copilot_memory_context(
        MagicMock(),
        ctx=ctx,
        store_id=ctx.store_id,
        query_text="general note",
    )

    assert len(context.get("store_memories", [])) <= 5
    import json

    assert len(json.dumps(context)) <= MAX_MEMORY_CONTEXT_CHARS
    assert score_store_memory(memories[0], {"note"}) >= 1


def test_retrieve_copilot_memory_context_empty_when_no_prefs_or_memories() -> None:
    ctx = _make_ctx(preferences={})
    repo = MagicMock()
    repo.list_memories.return_value = []

    svc = MemoryService(repo=repo)
    context = svc.retrieve_copilot_memory_context(
        MagicMock(),
        ctx=ctx,
        store_id=ctx.store_id,
        query_text="anything",
    )
    assert context == {}

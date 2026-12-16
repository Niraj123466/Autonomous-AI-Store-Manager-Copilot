"""Feature 009 Manager & Store Memory API endpoints."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from app.core.deps import AuthenticatedContext, get_current_context, get_db
from app.schemas.memory import (
    StoreMemoryCreate,
    StoreMemoryListOut,
    StoreMemoryOut,
    StoreMemoryUpdate,
)
from app.schemas.preferences import PreferencesResponse, UpdatePreferencesRequest
from app.services.memory_service import MemoryService

router = APIRouter(prefix="/memory", tags=["memory"])


def _get_memory_service() -> MemoryService:
    return MemoryService()


@router.get("/preferences", response_model=PreferencesResponse)
def get_my_memory_preferences_endpoint(
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
) -> PreferencesResponse:
    """Return only the authenticated user's own private preferences."""
    return PreferencesResponse(preferences=_get_memory_service().get_own_preferences(ctx))


@router.patch("/preferences", response_model=PreferencesResponse)
def update_my_memory_preferences_endpoint(
    payload: UpdatePreferencesRequest,
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
) -> PreferencesResponse:
    """Update only the authenticated user's own private preferences."""
    updated = _get_memory_service().update_own_preferences(db, ctx, payload.preferences)
    return PreferencesResponse(preferences=updated)


@router.get("/stores", response_model=StoreMemoryListOut)
def list_store_memories_endpoint(
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
    store_id: Annotated[uuid.UUID | None, Query()] = None,
    category: Annotated[str | None, Query(max_length=64)] = None,
    include_inactive: Annotated[bool, Query()] = False,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> StoreMemoryListOut:
    """List store memories within the caller's authorized organization/store scope."""
    items = _get_memory_service().list_store_memories(
        db,
        ctx,
        store_id=store_id,
        category=category,
        include_inactive=include_inactive,
        limit=limit,
    )
    return StoreMemoryListOut(items=[StoreMemoryOut.model_validate(item) for item in items])


@router.post("/stores", response_model=StoreMemoryOut, status_code=status.HTTP_201_CREATED)
def create_store_memory_endpoint(
    payload: StoreMemoryCreate,
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
) -> StoreMemoryOut:
    """Create a store-scoped memory record."""
    created = _get_memory_service().create_store_memory(db, ctx, payload)
    return StoreMemoryOut.model_validate(created)


@router.get("/stores/{memory_id}", response_model=StoreMemoryOut)
def get_store_memory_endpoint(
    memory_id: uuid.UUID,
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
) -> StoreMemoryOut:
    """Fetch a single store memory record by ID within permitted scope."""
    memory = _get_memory_service().get_store_memory(db, ctx, memory_id)
    return StoreMemoryOut.model_validate(memory)


@router.patch("/stores/{memory_id}", response_model=StoreMemoryOut)
def update_store_memory_endpoint(
    memory_id: uuid.UUID,
    payload: StoreMemoryUpdate,
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
) -> StoreMemoryOut:
    """Update a store memory record within permitted scope."""
    updated = _get_memory_service().update_store_memory(db, ctx, memory_id, payload)
    return StoreMemoryOut.model_validate(updated)


@router.delete("/stores/{memory_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_store_memory_endpoint(
    memory_id: uuid.UUID,
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
) -> Response:
    """Delete a store memory record within permitted scope."""
    _get_memory_service().delete_store_memory(db, ctx, memory_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)

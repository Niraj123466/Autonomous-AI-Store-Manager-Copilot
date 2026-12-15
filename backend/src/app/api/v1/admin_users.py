"""Administrator user/Manager provisioning and governance endpoints."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.core.deps import AuthenticatedContext, get_db, require_admin
from app.schemas.user import (
    CreateManagerRequest,
    UpdateManagerRequest,
    UserListResponse,
    UserSummary,
)
from app.services import user_service

router = APIRouter(prefix="/admin/users", tags=["admin-users"])


@router.get("", response_model=UserListResponse)
def list_users_endpoint(
    ctx: Annotated[AuthenticatedContext, Depends(require_admin)],
    db: Annotated[Session, Depends(get_db)],
    store_id: Annotated[uuid.UUID | None, Query()] = None,
    role: Annotated[str | None, Query()] = None,
    is_active: Annotated[bool | None, Query()] = None,
) -> UserListResponse:
    """List users within the Administrator's organization."""
    users = user_service.list_users(
        db, ctx=ctx, store_id=store_id, role=role, is_active=is_active
    )
    return UserListResponse(items=[UserSummary.model_validate(u) for u in users])


@router.post("", response_model=UserSummary, status_code=status.HTTP_201_CREATED)
def create_manager_endpoint(
    payload: CreateManagerRequest,
    ctx: Annotated[AuthenticatedContext, Depends(require_admin)],
    db: Annotated[Session, Depends(get_db)],
) -> UserSummary:
    """Provision a Manager account assigned to a store in the Admin's organization."""
    manager = user_service.create_manager(db, ctx=ctx, payload=payload)
    return UserSummary.model_validate(manager)


@router.patch("/{user_id}", response_model=UserSummary)
def update_manager_endpoint(
    user_id: uuid.UUID,
    payload: UpdateManagerRequest,
    ctx: Annotated[AuthenticatedContext, Depends(require_admin)],
    db: Annotated[Session, Depends(get_db)],
) -> UserSummary:
    """Update Manager profile, store assignment, or active status."""
    manager = user_service.update_manager(db, ctx=ctx, user_id=user_id, payload=payload)
    return UserSummary.model_validate(manager)


@router.post("/{user_id}/deactivate", response_model=UserSummary)
def deactivate_manager_endpoint(
    user_id: uuid.UUID,
    ctx: Annotated[AuthenticatedContext, Depends(require_admin)],
    db: Annotated[Session, Depends(get_db)],
) -> UserSummary:
    """Immediately deactivate a Manager account and revoke all active sessions/tokens."""
    manager = user_service.deactivate_manager(db, ctx=ctx, user_id=user_id)
    return UserSummary.model_validate(manager)

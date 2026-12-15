"""Manager-private profile and preferences API endpoints."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.deps import AuthenticatedContext, get_current_context, get_db
from app.repositories import user_repository
from app.schemas.preferences import PreferencesResponse, UpdatePreferencesRequest
from app.services import audit_service

router = APIRouter(prefix="/users", tags=["users"])


def can_access_user_preferences(
    *, ctx: AuthenticatedContext, target_user_id: uuid.UUID
) -> bool:
    """Return True if caller owns the preferences or is an Administrator."""
    return ctx.user_id == target_user_id or ctx.role == "Administrator"


@router.get("/me/preferences", response_model=PreferencesResponse)
def get_my_preferences_endpoint(
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
) -> PreferencesResponse:
    """Return the authenticated user's own private preferences."""
    return PreferencesResponse(preferences=dict(ctx.user.preferences_json))


@router.patch("/me/preferences", response_model=PreferencesResponse)
def update_my_preferences_endpoint(
    payload: UpdatePreferencesRequest,
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
) -> PreferencesResponse:
    """Update only the authenticated user's own private preferences."""
    ctx.user.preferences_json = dict(payload.preferences)
    db.commit()
    db.refresh(ctx.user)
    return PreferencesResponse(preferences=dict(ctx.user.preferences_json))


@router.get("/{user_id}/preferences", response_model=PreferencesResponse)
def get_user_preferences_endpoint(
    user_id: uuid.UUID,
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
) -> PreferencesResponse:
    """Read a user's preferences only if caller is the owner or an Administrator."""
    if not can_access_user_preferences(ctx=ctx, target_user_id=user_id):
        audit_service.record_event(
            db,
            event_type="authz.denied",
            outcome="denied",
            visibility_scope="admin_only",
            organization_id=ctx.organization_id,
            store_id=ctx.store_id,
            actor_user_id=ctx.user_id,
            actor_role=ctx.role,
            target_type="user_preferences",
            target_id=str(user_id),
            details={"reason": "cross_manager_private_access_denied"},
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "AUTHZ_USER_FORBIDDEN",
                "message": "Cannot access another manager's private preferences.",
            },
        )

    target = user_repository.get_user_by_id_in_org(
        db, user_id=user_id, organization_id=ctx.organization_id
    )
    if target is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "USER_NOT_FOUND", "message": "User not found."},
        )
    return PreferencesResponse(preferences=dict(target.preferences_json))


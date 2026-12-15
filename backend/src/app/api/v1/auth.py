"""Authentication and session lifecycle API endpoints."""

from typing import Annotated

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from app.core.deps import AuthenticatedContext, get_current_context, get_db
from app.schemas.auth import LoginRequest, LogoutRequest, RefreshRequest, TokenResponse
from app.schemas.user import UserSummary
from app.services import auth_service

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login", response_model=TokenResponse)
def login_endpoint(
    payload: LoginRequest,
    db: Annotated[Session, Depends(get_db)],
) -> TokenResponse:
    """Authenticate credentials and issue short-lived JWT + opaque refresh token."""
    return auth_service.login(db, email=payload.email, password=payload.password)


@router.post("/refresh", response_model=TokenResponse)
def refresh_endpoint(
    payload: RefreshRequest,
    db: Annotated[Session, Depends(get_db)],
) -> TokenResponse:
    """Rotate refresh token and detect token replay."""
    return auth_service.refresh(db, refresh_token=payload.refresh_token)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout_endpoint(
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
    payload: LogoutRequest | None = None,
) -> Response:
    """Revoke current session or all active sessions for the authenticated user."""
    all_sessions = payload.all_sessions if payload is not None else False
    auth_service.logout(db, ctx=ctx, all_sessions=all_sessions)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/me", response_model=UserSummary)
def me_endpoint(
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
) -> UserSummary:
    """Return authoritative identity and scope for the current authenticated user."""
    return UserSummary.model_validate(ctx.user)


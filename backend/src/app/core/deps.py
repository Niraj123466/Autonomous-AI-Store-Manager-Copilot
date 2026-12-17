"""FastAPI dependencies for DB session, authentication, RBAC, and store scope."""

import uuid
from collections.abc import Generator
from datetime import UTC, datetime
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import InvalidTokenError, decode_access_token
from app.db import security_context
from app.db.session import get_db_session
from app.models.session import UserSession
from app.models.store import Store
from app.models.user import User
from app.services import audit_service

_bearer_scheme = HTTPBearer(auto_error=False)


class AuthenticatedContext:
    """Authoritative server-side identity and scope loaded from PostgreSQL."""

    def __init__(self, user: User, session: UserSession) -> None:
        self.user = user
        self.session = session

    @property
    def user_id(self) -> uuid.UUID:
        return self.user.id

    @property
    def role(self) -> str:
        return self.user.role

    @property
    def organization_id(self) -> uuid.UUID:
        return self.user.organization_id

    @property
    def store_id(self) -> uuid.UUID | None:
        return self.user.store_id


def get_db() -> Generator[Session, None, None]:
    """Yield a database session for FastAPI dependency injection."""
    yield from get_db_session()


def get_current_context(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)],
    db: Annotated[Session, Depends(get_db)],
) -> AuthenticatedContext:
    """Validate JWT, verify active PostgreSQL session + user, and return authoritative context."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "AUTH_UNAUTHORIZED", "message": "Authentication required."},
        )

    try:
        claims = decode_access_token(credentials.credentials)
        user_id = uuid.UUID(str(claims["sub"]))
        session_id = uuid.UUID(str(claims["sid"]))
    except (InvalidTokenError, ValueError, KeyError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "AUTH_UNAUTHORIZED", "message": "Invalid or expired access token."},
        ) from exc

    boot = security_context.authenticate_session(db, session_id=session_id, user_id=user_id)
    if boot is None:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={
                "code": "AUTH_SESSION_REVOKED",
                "message": "Session revoked or account inactive.",
            },
        )

    scope_mode = "store" if boot.store_id is not None else "org_wide"
    security_context.set_security_context(
        db,
        organization_id=boot.organization_id,
        store_id=boot.store_id,
        actor_role=boot.role,
        scope_mode=scope_mode,
        actor_user_id=boot.user_id,
    )

    row = db.execute(
        select(UserSession, User)
        .join(User, UserSession.user_id == User.id)
        .where(UserSession.id == session_id, User.id == boot.user_id)
    ).first()

    if row is None:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "AUTH_UNAUTHORIZED", "message": "Session not found."},
        )

    session_obj, user_obj = row
    now = datetime.now(UTC)
    if (
        session_obj.revoked_at is not None
        or session_obj.expires_at <= now
        or not user_obj.is_active
    ):
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={
                "code": "AUTH_SESSION_REVOKED",
                "message": "Session revoked or account inactive.",
            },
        )

    return AuthenticatedContext(user=user_obj, session=session_obj)


def get_current_user(
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
) -> User:
    """Return authoritative User model for the current authenticated request."""
    return ctx.user


def require_admin(
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
) -> AuthenticatedContext:
    """Enforce Administrator role server-side and audit denials."""
    if ctx.role != "Administrator":
        audit_service.record_event(
            db,
            event_type="authz.denied",
            outcome="denied",
            visibility_scope="admin_only",
            organization_id=ctx.organization_id,
            store_id=ctx.store_id,
            actor_user_id=ctx.user_id,
            actor_role=ctx.role,
            target_type="admin_endpoint",
            details={"reason": "administrator_role_required"},
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "AUTHZ_FORBIDDEN", "message": "Administrator privileges required."},
        )
    return ctx


def require_store_access(
    store_id: uuid.UUID,
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
) -> AuthenticatedContext:
    """Enforce store-level isolation for Managers while allowing Administrator org oversight."""
    if ctx.role == "Administrator":
        return ctx
    if ctx.store_id != store_id:
        audit_service.record_event(
            db,
            event_type="authz.denied",
            outcome="denied",
            visibility_scope="admin_only",
            organization_id=ctx.organization_id,
            store_id=ctx.store_id,
            actor_user_id=ctx.user_id,
            actor_role=ctx.role,
            target_type="store",
            target_id=str(store_id),
            details={"reason": "cross_store_access_denied"},
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "AUTHZ_STORE_FORBIDDEN", "message": "Access to this store is denied."},
        )
    return ctx


def require_store_scope(
    store_id: uuid.UUID,
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
) -> AuthenticatedContext:
    """Verify store exists within caller's organization and enforce Manager store isolation."""
    store = db.scalar(select(Store).where(Store.id == store_id))
    if store is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "STORE_NOT_FOUND", "message": "Store not found."},
        )
    if store.organization_id != ctx.organization_id or (
        ctx.role != "Administrator" and ctx.store_id != store_id
    ):
        audit_service.record_event(
            db,
            event_type="authz.denied",
            outcome="denied",
            visibility_scope="admin_only",
            organization_id=ctx.organization_id,
            store_id=ctx.store_id,
            actor_user_id=ctx.user_id,
            actor_role=ctx.role,
            target_type="store",
            target_id=str(store_id),
            details={"reason": "cross_store_access_denied"},
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "AUTHZ_STORE_FORBIDDEN", "message": "Access to this store is denied."},
        )
    return ctx

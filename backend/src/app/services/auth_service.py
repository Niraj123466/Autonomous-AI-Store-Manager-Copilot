"""Authentication, refresh-token rotation, replay detection, and logout service."""

from datetime import UTC, datetime, timedelta

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.deps import AuthenticatedContext
from app.core.security import (
    create_access_token,
    generate_refresh_token,
    hash_refresh_token,
    verify_password,
)
from app.db import security_context
from app.repositories import session_repository, user_repository
from app.schemas.auth import TokenResponse
from app.schemas.user import UserSummary
from app.services import audit_service


def login(
    db: Session,
    *,
    email: str,
    password: str,
    settings: Settings | None = None,
) -> TokenResponse:
    """Authenticate user credentials and create a new session + initial refresh token."""
    cfg = settings or get_settings()
    normalized_email = email.strip().lower()
    identity = security_context.authenticate_login(db, email=normalized_email)

    if identity is None:
        security_context.record_preauth_security_event(
            db,
            event_type="auth.login_failed",
            outcome="failure",
            target_id=normalized_email,
            reason="invalid_credentials",
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "AUTH_INVALID_CREDENTIALS", "message": "Invalid email or password."},
        )

    if not identity.is_active:
        audit_service.record_event(
            db,
            event_type="auth.login_failed",
            outcome="denied",
            visibility_scope="admin_only",
            organization_id=identity.organization_id,
            store_id=identity.store_id,
            actor_user_id=identity.user_id,
            actor_role=identity.role,
            target_type="user",
            target_id=str(identity.user_id),
            details={"reason": "account_inactive"},
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "AUTH_ACCOUNT_INACTIVE", "message": "Account is deactivated."},
        )

    security_context.set_security_context(
        db,
        organization_id=identity.organization_id,
        store_id=identity.store_id,
        actor_role=identity.role,
        scope_mode="store" if identity.store_id is not None else "org_wide",
        actor_user_id=identity.user_id,
    )
    user = user_repository.get_user_by_id(db, identity.user_id)

    if user is None or not verify_password(password, user.password_hash):
        audit_service.record_event(
            db,
            event_type="auth.login_failed",
            outcome="failure",
            visibility_scope="admin_only",
            organization_id=identity.organization_id,
            store_id=identity.store_id,
            actor_user_id=identity.user_id,
            actor_role=identity.role,
            target_type="user",
            target_id=normalized_email,
            details={"reason": "invalid_credentials"},
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "AUTH_INVALID_CREDENTIALS", "message": "Invalid email or password."},
        )

    now = datetime.now(UTC)
    refresh_expires_at = now + timedelta(days=cfg.refresh_token_ttl_days)
    session_obj = session_repository.create_session(
        db, user_id=user.id, expires_at=refresh_expires_at
    )
    raw_refresh = generate_refresh_token()
    session_repository.create_refresh_token(
        db,
        session_id=session_obj.id,
        token_hash=hash_refresh_token(raw_refresh),
        expires_at=refresh_expires_at,
    )
    access_token = create_access_token(
        user_id=user.id,
        session_id=session_obj.id,
        role=user.role,
        organization_id=user.organization_id,
        store_id=user.store_id,
        settings=cfg,
    )

    audit_service.record_event(
        db,
        event_type="auth.login_success",
        outcome="success",
        visibility_scope="store_policy_permitted" if user.store_id else "admin_only",
        organization_id=user.organization_id,
        store_id=user.store_id,
        actor_user_id=user.id,
        actor_role=user.role,
        target_type="session",
        target_id=str(session_obj.id),
    )
    db.commit()

    return TokenResponse(
        access_token=access_token,
        refresh_token=raw_refresh,
        expires_in=cfg.access_token_ttl_minutes * 60,
        user=UserSummary.model_validate(user),
    )


def refresh(
    db: Session,
    *,
    refresh_token: str,
    settings: Settings | None = None,
) -> TokenResponse:
    """Rotate refresh token and detect replay of previously rotated tokens."""
    cfg = settings or get_settings()
    token_hash = hash_refresh_token(refresh_token)
    bootstrap = security_context.authenticate_refresh_token(db, token_hash=token_hash)

    if bootstrap is None:
        security_context.record_preauth_security_event(
            db,
            event_type="auth.refresh_failed",
            outcome="failure",
            target_id=None,
            reason="unknown_refresh_token",
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "AUTH_INVALID_REFRESH", "message": "Invalid refresh token."},
        )

    if not bootstrap.is_active:
        security_context.record_preauth_security_event(
            db,
            event_type="auth.refresh_failed",
            outcome="failure",
            target_id=None,
            reason="inactive_account",
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "AUTH_INVALID_REFRESH", "message": "Invalid refresh token."},
        )

    security_context.set_security_context(
        db,
        organization_id=bootstrap.organization_id,
        store_id=bootstrap.store_id,
        actor_role=bootstrap.role,
        scope_mode="store" if bootstrap.store_id is not None else "org_wide",
        actor_user_id=bootstrap.user_id,
    )
    ctx = session_repository.get_refresh_token_context(
        db, token_hash=token_hash, lock_for_update=True
    )

    if ctx is None:
        audit_service.record_event(
            db,
            event_type="auth.refresh_failed",
            outcome="failure",
            visibility_scope="admin_only",
            details={"reason": "unknown_refresh_token"},
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "AUTH_INVALID_REFRESH", "message": "Invalid refresh token."},
        )

    token_obj, session_obj, user = ctx
    now = datetime.now(UTC)

    # Replay detection: reusing a token that was already rotated (used_at IS NOT NULL)
    if token_obj.used_at is not None:
        session_repository.revoke_session_and_tokens(
            db,
            session_id=session_obj.id,
            revoked_at=now,
            reason="refresh_replay_detected",
        )
        audit_service.record_event(
            db,
            event_type="auth.refresh_replay_detected",
            outcome="denied",
            visibility_scope="admin_only",
            organization_id=user.organization_id,
            store_id=user.store_id,
            actor_user_id=user.id,
            actor_role=user.role,
            target_type="session",
            target_id=str(session_obj.id),
            details={"replayed_token_id": str(token_obj.id)},
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={
                "code": "AUTH_REFRESH_REPLAY",
                "message": "Refresh token reuse detected; session revoked.",
            },
        )

    if (
        token_obj.revoked_at is not None
        or token_obj.expires_at <= now
        or session_obj.revoked_at is not None
        or session_obj.expires_at <= now
        or not user.is_active
    ):
        audit_service.record_event(
            db,
            event_type="auth.refresh_failed",
            outcome="denied",
            visibility_scope="admin_only",
            organization_id=user.organization_id,
            store_id=user.store_id,
            actor_user_id=user.id,
            actor_role=user.role,
            target_type="session",
            target_id=str(session_obj.id),
            details={"reason": "revoked_expired_or_inactive"},
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "AUTH_SESSION_REVOKED", "message": "Session expired or revoked."},
        )

    # Normal rotation: invalidate current token and issue replacement
    new_raw_refresh = generate_refresh_token()
    new_expires_at = now + timedelta(days=cfg.refresh_token_ttl_days)
    new_token_obj = session_repository.create_refresh_token(
        db,
        session_id=session_obj.id,
        token_hash=hash_refresh_token(new_raw_refresh),
        expires_at=new_expires_at,
    )
    token_obj.used_at = now
    token_obj.replaced_by_token_id = new_token_obj.id
    session_obj.last_used_at = now

    access_token = create_access_token(
        user_id=user.id,
        session_id=session_obj.id,
        role=user.role,
        organization_id=user.organization_id,
        store_id=user.store_id,
        settings=cfg,
    )
    db.commit()

    return TokenResponse(
        access_token=access_token,
        refresh_token=new_raw_refresh,
        expires_in=cfg.access_token_ttl_minutes * 60,
    )


def logout(
    db: Session,
    *,
    ctx: AuthenticatedContext,
    all_sessions: bool = False,
) -> None:
    """Revoke current session or all active sessions for the authenticated user."""
    now = datetime.now(UTC)
    if all_sessions:
        session_repository.revoke_all_user_sessions_and_tokens(
            db, user_id=ctx.user_id, revoked_at=now, reason="logout_all"
        )
        event_type = "auth.logout_all"
    else:
        session_repository.revoke_session_and_tokens(
            db, session_id=ctx.session.id, revoked_at=now, reason="logout"
        )
        event_type = "auth.logout"

    audit_service.record_event(
        db,
        event_type=event_type,
        outcome="success",
        visibility_scope="store_policy_permitted" if ctx.store_id else "admin_only",
        organization_id=ctx.organization_id,
        store_id=ctx.store_id,
        actor_user_id=ctx.user_id,
        actor_role=ctx.role,
        target_type="session",
        target_id=str(ctx.session.id),
    )
    db.commit()


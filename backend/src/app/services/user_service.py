"""User governance and initial Administrator bootstrap service."""

import uuid
from datetime import UTC, datetime

from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.deps import AuthenticatedContext
from app.core.security import hash_password
from app.models.user import User
from app.repositories import session_repository, user_repository
from app.schemas.user import CreateManagerRequest, UpdateManagerRequest
from app.services import audit_service


class BootstrapConfigError(RuntimeError):
    """Raised when initial Administrator bootstrap configuration is missing or invalid."""


def bootstrap_initial_admin(db: Session, *, settings: Settings | None = None) -> User | None:
    """Idempotently ensure BOOTSTRAP_ORG_CODE and initial Administrator exist.

    Runs independently of seed-demo inside a single transaction; rolls back cleanly on failure.
    """
    cfg = settings or get_settings()
    try:
        org = user_repository.get_organization_by_code(db, cfg.bootstrap_org_code)
        if org is None:
            org = user_repository.create_organization(
                db, code=cfg.bootstrap_org_code, name=cfg.bootstrap_org_name
            )

        if user_repository.count_administrators(db) > 0:
            audit_service.record_event(
                db,
                event_type="system.bootstrap",
                outcome="success",
                visibility_scope="admin_only",
                organization_id=org.id,
                target_type="organization",
                target_id=org.code,
                details={"action": "skipped_admin_already_exists"},
            )
            db.commit()
            return None

        if not cfg.bootstrap_admin_email or not cfg.bootstrap_admin_password:
            raise BootstrapConfigError(
                "BOOTSTRAP_ADMIN_EMAIL and BOOTSTRAP_ADMIN_PASSWORD must be configured "
                "when zero Administrators exist."
            )

        admin = user_repository.create_user(
            db,
            organization_id=org.id,
            store_id=None,
            email=cfg.bootstrap_admin_email,
            full_name="System Administrator",
            password_hash=hash_password(cfg.bootstrap_admin_password),
            role="Administrator",
        )
        audit_service.record_event(
            db,
            event_type="system.bootstrap",
            outcome="success",
            visibility_scope="admin_only",
            organization_id=org.id,
            actor_user_id=admin.id,
            actor_role=admin.role,
            target_type="user",
            target_id=str(admin.id),
            details={"action": "created_initial_admin", "org_code": org.code},
        )
        db.commit()
        return admin
    except Exception:
        db.rollback()
        raise


def list_users(
    db: Session,
    *,
    ctx: AuthenticatedContext,
    store_id: uuid.UUID | None = None,
    role: str | None = None,
    is_active: bool | None = None,
) -> list[User]:
    """List users within the Administrator's organization."""
    return user_repository.list_users_in_org(
        db,
        organization_id=ctx.organization_id,
        store_id=store_id,
        role=role,
        is_active=is_active,
    )


def create_manager(
    db: Session, *, ctx: AuthenticatedContext, payload: CreateManagerRequest
) -> User:
    """Provision a Manager account scoped to a valid store in the Admin's organization."""
    store = user_repository.get_store_in_organization(
        db, store_id=payload.store_id, organization_id=ctx.organization_id
    )
    if store is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "STORE_NOT_FOUND",
                "message": "Target store not found in organization.",
            },
        )

    try:
        manager = user_repository.create_user(
            db,
            organization_id=ctx.organization_id,
            store_id=store.id,
            email=payload.email,
            full_name=payload.full_name,
            password_hash=hash_password(payload.password),
            role="Manager",
        )
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "USER_ALREADY_EXISTS",
                "message": "A user with this email already exists.",
            },
        ) from exc

    audit_service.record_event(
        db,
        event_type="admin.user_created",
        outcome="success",
        visibility_scope="store_policy_permitted",
        organization_id=ctx.organization_id,
        store_id=store.id,
        actor_user_id=ctx.user_id,
        actor_role=ctx.role,
        target_type="user",
        target_id=str(manager.id),
        details={"role": "Manager", "store_id": str(store.id)},
    )
    db.commit()
    db.refresh(manager)
    return manager


def update_manager(
    db: Session,
    *,
    ctx: AuthenticatedContext,
    user_id: uuid.UUID,
    payload: UpdateManagerRequest,
) -> User:
    """Update a Manager's name, store assignment, or active status."""
    target = user_repository.get_user_by_id_in_org(
        db, user_id=user_id, organization_id=ctx.organization_id
    )
    if target is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "USER_NOT_FOUND", "message": "User not found."},
        )
    if target.role != "Manager":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "ADMIN_ACCOUNT_PROTECTED",
                "message": "Only Manager accounts can be modified via this endpoint.",
            },
        )

    if payload.store_id is not None:
        store = user_repository.get_store_in_organization(
            db, store_id=payload.store_id, organization_id=ctx.organization_id
        )
        if store is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={
                    "code": "STORE_NOT_FOUND",
                    "message": "Target store not found in organization.",
                },
            )
        target.store_id = store.id

    if payload.full_name is not None:
        target.full_name = payload.full_name

    deactivated_now = False
    if payload.is_active is not None:
        if target.is_active and not payload.is_active:
            deactivated_now = True
        target.is_active = payload.is_active

    if deactivated_now:
        session_repository.revoke_all_user_sessions_and_tokens(
            db,
            user_id=target.id,
            revoked_at=datetime.now(UTC),
            reason="user_deactivated",
        )
        event_type = "admin.user_deactivated"
    else:
        event_type = "admin.user_updated"

    audit_service.record_event(
        db,
        event_type=event_type,
        outcome="success",
        visibility_scope="store_policy_permitted",
        organization_id=ctx.organization_id,
        store_id=target.store_id,
        actor_user_id=ctx.user_id,
        actor_role=ctx.role,
        target_type="user",
        target_id=str(target.id),
        details={"is_active": target.is_active, "store_id": str(target.store_id)},
    )
    db.commit()
    db.refresh(target)
    return target


def deactivate_manager(
    db: Session, *, ctx: AuthenticatedContext, user_id: uuid.UUID
) -> User:
    """Deactivate a Manager account and immediately revoke all active sessions/tokens."""
    return update_manager(
        db,
        ctx=ctx,
        user_id=user_id,
        payload=UpdateManagerRequest(is_active=False),
    )

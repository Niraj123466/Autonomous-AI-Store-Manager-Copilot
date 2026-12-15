"""Audit log query endpoint enforcing Administrator vs. Manager visibility."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.deps import AuthenticatedContext, get_current_context, get_db
from app.schemas.audit import AuditLogListResponse, AuditLogOut
from app.services import audit_service

router = APIRouter(prefix="/audit-logs", tags=["audit-logs"])


@router.get("", response_model=AuditLogListResponse)
def list_audit_logs_endpoint(
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
    store_id: Annotated[uuid.UUID | None, Query()] = None,
    event_type: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> AuditLogListResponse:
    """List audit logs with strict role and store-scope visibility filtering."""
    if ctx.role != "Administrator" and store_id is not None and store_id != ctx.store_id:
        audit_service.record_event(
            db,
            event_type="authz.denied",
            outcome="denied",
            visibility_scope="admin_only",
            organization_id=ctx.organization_id,
            store_id=ctx.store_id,
            actor_user_id=ctx.user_id,
            actor_role=ctx.role,
            target_type="audit_logs",
            target_id=str(store_id),
            details={"reason": "cross_store_audit_access_denied"},
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "AUTHZ_AUDIT_FORBIDDEN",
                "message": "Cannot access audit logs outside your assigned store.",
            },
        )

    entries = audit_service.list_events(
        db,
        viewer_role=ctx.role,
        viewer_store_id=ctx.store_id,
        filter_store_id=store_id,
        event_type=event_type,
        limit=limit,
        offset=offset,
    )
    return AuditLogListResponse(items=[AuditLogOut.model_validate(e) for e in entries])


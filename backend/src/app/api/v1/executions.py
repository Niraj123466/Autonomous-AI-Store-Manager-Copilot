"""FastAPI v1 routes for Feature 006 — Autonomous Execution."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.exceptions import (
    AutonomousExecutionForbiddenError,
    AutonomousExecutionNotFoundError,
)
from app.core.deps import AuthenticatedContext, get_current_context, get_db
from app.db import security_context
from app.models.store import Store
from app.repositories.autonomous_execution_repository import AutonomousExecutionRepository
from app.schemas.autonomous_execution import (
    AutonomousExecutionJobOut,
    AutonomousExecutionStateOut,
    AutonomousPolicyEntryOut,
    ExecutionScanRequest,
    ExecutionScanResponse,
    ExecutionStateChangeRequest,
    JobReconcileRequest,
    ScheduledExecutionRequest,
    SimulatedNotificationOut,
)
from app.services.autonomous_execution_service import AutonomousExecutionService
from app.services.autonomous_policy_service import AutonomousPolicyService

router = APIRouter(tags=["autonomous-execution"])
_optional_bearer = HTTPBearer(auto_error=False)


def _svc() -> AutonomousExecutionService:
    return AutonomousExecutionService()


def _repo() -> AutonomousExecutionRepository:
    return AutonomousExecutionRepository()


def _policy_svc() -> AutonomousPolicyService:
    return AutonomousPolicyService()


@router.post(
    "/stores/{store_id}/executions/scan",
    response_model=ExecutionScanResponse,
)
def trigger_execution_scan(
    store_id: uuid.UUID,
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
    body: ExecutionScanRequest | None = None,
) -> ExecutionScanResponse:
    svc = _svc()
    store = svc.authorize_store_access(db, ctx=ctx, store_id=store_id, action="executions.scan")
    req = body or ExecutionScanRequest()
    return svc.scan_and_enqueue(
        db,
        store=store,
        trigger_type="manual",
        activities=req.activities,
        idempotency_key=req.idempotency_key,
        actor_user_id=ctx.user_id,
        actor_role=ctx.role,
        process_inline=req.process_inline,
    )


@router.post(
    "/executions/scheduled-runs",
    response_model=ExecutionScanResponse,
)
def trigger_scheduled_execution_scan(
    body: ScheduledExecutionRequest,
    db: Annotated[Session, Depends(get_db)],
    x_execution_schedule_token: Annotated[str | None, Header()] = None,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_optional_bearer)] = None,
) -> ExecutionScanResponse:
    svc = _svc()
    actor_user_id: uuid.UUID | None = None
    actor_role = "system_scheduler"

    if x_execution_schedule_token is not None:
        if not svc.verify_schedule_token(x_execution_schedule_token):
            security_context.record_preauth_security_event(
                db,
                event_type="auth.scheduled_token_denied",
                outcome="denied",
                target_id="executions.scheduled_run",
                reason="invalid_schedule_token",
            )
            db.commit()
            raise AutonomousExecutionForbiddenError("Invalid scheduled execution token.")
        svc.check_schedule_allowlists(
            organization_id=body.organization_id, store_id=body.store_id
        )
        security_context.set_security_context(
            db,
            organization_id=body.organization_id,
            store_id=body.store_id,
            actor_role="system_scheduler",
            scope_mode="store",
        )
    elif credentials is not None:
        ctx = get_current_context(credentials=credentials, db=db)
        if ctx.role != "Administrator":
            raise AutonomousExecutionForbiddenError(
                "Only Administrators or scheduled machine tokens may trigger scheduled scans."
            )
        if ctx.organization_id != body.organization_id:
            raise AutonomousExecutionForbiddenError("Cross-organization scheduled scan denied.")
        actor_user_id = ctx.user_id
        actor_role = ctx.role
    else:
        raise AutonomousExecutionForbiddenError("Missing scheduled execution credentials.")

    store = db.scalar(
        select(Store).where(
            Store.id == body.store_id,
            Store.organization_id == body.organization_id,
            Store.is_active.is_(True),
        )
    )
    if store is None:
        raise AutonomousExecutionNotFoundError("Store not found in organization.")

    return svc.scan_and_enqueue(
        db,
        store=store,
        trigger_type="scheduled",
        activities=body.activities,
        idempotency_key=body.idempotency_key,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        process_inline=False,
    )


@router.get(
    "/stores/{store_id}/executions/jobs",
    response_model=list[AutonomousExecutionJobOut],
)
def list_execution_jobs(
    store_id: uuid.UUID,
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
    job_status: Annotated[str | None, Query(alias="status")] = None,
    activity_code: Annotated[str | None, Query()] = None,
    classification: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[AutonomousExecutionJobOut]:
    svc = _svc()
    store = svc.authorize_store_access(db, ctx=ctx, store_id=store_id, action="executions.list")
    rows = _repo().list_jobs(
        db,
        organization_id=store.organization_id,
        store_id=store.id,
        status=job_status,
        activity_code=activity_code,
        classification=classification,
        limit=limit,
        offset=offset,
    )
    return [AutonomousExecutionJobOut.model_validate(r) for r in rows]


@router.get(
    "/stores/{store_id}/executions/jobs/{job_id}",
    response_model=AutonomousExecutionJobOut,
)
def get_execution_job(
    store_id: uuid.UUID,
    job_id: uuid.UUID,
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
) -> AutonomousExecutionJobOut:
    svc = _svc()
    store = svc.authorize_store_access(db, ctx=ctx, store_id=store_id, action="executions.read")
    job = _repo().get_job_by_id(
        db, organization_id=store.organization_id, store_id=store.id, job_id=job_id
    )
    if job is None:
        raise AutonomousExecutionNotFoundError("Autonomous execution job not found.")
    return AutonomousExecutionJobOut.model_validate(job)


@router.post(
    "/stores/{store_id}/executions/jobs/{job_id}/reconcile",
    response_model=AutonomousExecutionJobOut,
)
def reconcile_execution_job(
    store_id: uuid.UUID,
    job_id: uuid.UUID,
    body: JobReconcileRequest,
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
) -> AutonomousExecutionJobOut:
    svc = _svc()
    store = svc.authorize_store_access(
        db, ctx=ctx, store_id=store_id, action="executions.reconcile"
    )
    job = svc.reconcile_job(
        db,
        store=store,
        job_id=job_id,
        resolution=body.resolution,
        operator_note=body.operator_note,
        source_reference_id=body.source_reference_id,
        actor_user_id=ctx.user_id,
        actor_role=ctx.role,
    )
    return AutonomousExecutionJobOut.model_validate(job)


@router.get(
    "/stores/{store_id}/executions/state",
    response_model=AutonomousExecutionStateOut,
)
def get_execution_state(
    store_id: uuid.UUID,
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
) -> AutonomousExecutionStateOut:
    svc = _svc()
    store = svc.authorize_store_access(db, ctx=ctx, store_id=store_id, action="executions.state")
    return svc.get_state_out(db, store=store)


@router.post(
    "/stores/{store_id}/executions/pause",
    response_model=AutonomousExecutionStateOut,
)
def pause_execution(
    store_id: uuid.UUID,
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
    body: ExecutionStateChangeRequest | None = None,
) -> AutonomousExecutionStateOut:
    svc = _svc()
    store = svc.authorize_store_access(db, ctx=ctx, store_id=store_id, action="executions.pause")
    return svc.pause_execution(
        db,
        store=store,
        actor_user_id=ctx.user_id,
        actor_role=ctx.role,
        reason=body.reason if body else None,
    )


@router.post(
    "/stores/{store_id}/executions/resume",
    response_model=AutonomousExecutionStateOut,
)
def resume_execution(
    store_id: uuid.UUID,
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
    body: ExecutionStateChangeRequest | None = None,
) -> AutonomousExecutionStateOut:
    svc = _svc()
    store = svc.authorize_store_access(db, ctx=ctx, store_id=store_id, action="executions.resume")
    return svc.resume_execution(
        db,
        store=store,
        actor_user_id=ctx.user_id,
        actor_role=ctx.role,
        reason=body.reason if body else None,
    )


@router.get(
    "/stores/{store_id}/executions/policies",
    response_model=list[AutonomousPolicyEntryOut],
)
def list_execution_policies(
    store_id: uuid.UUID,
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
) -> list[AutonomousPolicyEntryOut]:
    svc = _svc()
    store = svc.authorize_store_access(
        db, ctx=ctx, store_id=store_id, action="executions.policies.read"
    )
    return _policy_svc().list_effective_policies(
        db, organization_id=store.organization_id, store_id=store.id
    )


@router.put(
    "/stores/{store_id}/executions/policies/{policy_key}",
    response_model=AutonomousPolicyEntryOut,
    status_code=status.HTTP_200_OK,
)
def upsert_execution_policy(
    store_id: uuid.UUID,
    policy_key: str,
    body: dict[str, object],
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
) -> AutonomousPolicyEntryOut:
    svc = _svc()
    store = svc.authorize_store_access(
        db, ctx=ctx, store_id=store_id, action="executions.policies.write"
    )
    entry = _policy_svc().upsert_store_policy(
        db,
        organization_id=store.organization_id,
        store_id=store.id,
        policy_key=policy_key,
        value=body,
        actor_user_id=ctx.user_id,
        actor_role=ctx.role,
    )
    db.commit()
    return entry


@router.get(
    "/stores/{store_id}/executions/notifications",
    response_model=list[SimulatedNotificationOut],
)
def list_execution_notifications(
    store_id: uuid.UUID,
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
    task_id: Annotated[uuid.UUID | None, Query()] = None,
    notification_type: Annotated[str | None, Query()] = None,
    recipient_type: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[SimulatedNotificationOut]:
    svc = _svc()
    store = svc.authorize_store_access(
        db, ctx=ctx, store_id=store_id, action="executions.notifications"
    )
    rows = _repo().list_notifications(
        db,
        organization_id=store.organization_id,
        store_id=store.id,
        task_id=task_id,
        notification_type=notification_type,
        recipient_type=recipient_type,
        limit=limit,
        offset=offset,
    )
    return [SimulatedNotificationOut.model_validate(r) for r in rows]

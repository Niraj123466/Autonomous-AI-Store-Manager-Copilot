"""FastAPI routes for Proactive Monitoring (Feature 005)."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.deps import AuthenticatedContext, get_current_context, get_db
from app.schemas.monitoring import (
    FindingActionRequest,
    FindingStatus,
    MonitoringActivityId,
    MonitoringFindingOut,
    MonitoringPolicyEntryOut,
    MonitoringPolicyKey,
    MonitoringPolicyUpdateRequest,
    MonitoringRunOut,
    MonitoringRunTriggerRequest,
    MonitoringStateChangeRequest,
    MonitoringStateOut,
    MonitoringStateWithLatestRunOut,
    PrioritizedIssuesResponse,
    ScheduledRunRequest,
    SeverityLevel,
)
from app.services.monitoring_service import MonitoringService

router = APIRouter(tags=["monitoring"])
_optional_bearer = HTTPBearer(auto_error=False)


def _service() -> MonitoringService:
    return MonitoringService()


@router.post(
    "/stores/{store_id}/monitoring/runs",
    response_model=MonitoringRunOut,
)
def trigger_store_monitoring_run(
    store_id: uuid.UUID,
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
    body: MonitoringRunTriggerRequest | None = None,
) -> MonitoringRunOut:
    """Trigger an on-demand monitoring evaluation for a store."""
    svc = _service()
    store = svc.authorize_store_access(
        db, ctx=ctx, store_id=store_id, action="monitoring.run_trigger"
    )
    run = svc.run_evaluation(
        db,
        store=store,
        trigger_type="manual",
        triggered_by_user_id=ctx.user.id,
        actor_role=ctx.user.role,
        activities=body.activities if body else None,
        idempotency_key=body.idempotency_key if body else None,
        commit=True,
    )
    return MonitoringRunOut.model_validate(run)


@router.get(
    "/stores/{store_id}/monitoring/runs",
    response_model=list[MonitoringRunOut],
)
def list_store_monitoring_runs(
    store_id: uuid.UUID,
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> list[MonitoringRunOut]:
    """List monitoring evaluation runs for a store."""
    svc = _service()
    store = svc.authorize_store_access(
        db, ctx=ctx, store_id=store_id, action="monitoring.runs_list"
    )
    runs = svc.list_runs(db, store=store, limit=limit, offset=offset)
    return [MonitoringRunOut.model_validate(r) for r in runs]


@router.get(
    "/stores/{store_id}/monitoring/state",
    response_model=MonitoringStateWithLatestRunOut,
)
def get_store_monitoring_state(
    store_id: uuid.UUID,
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
) -> MonitoringStateWithLatestRunOut:
    """Return store monitoring pause/resume state and latest run summary."""
    svc = _service()
    store = svc.authorize_store_access(
        db, ctx=ctx, store_id=store_id, action="monitoring.state_read"
    )
    state, latest = svc.get_state_with_latest_run(db, store=store)
    return MonitoringStateWithLatestRunOut(
        state=MonitoringStateOut.model_validate(state),
        latest_run=MonitoringRunOut.model_validate(latest) if latest else None,
    )


@router.post(
    "/stores/{store_id}/monitoring/pause",
    response_model=MonitoringStateOut,
)
def pause_store_monitoring(
    store_id: uuid.UUID,
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
    body: MonitoringStateChangeRequest | None = None,
) -> MonitoringStateOut:
    """Pause scheduled and event-driven proactive monitoring for a store."""
    svc = _service()
    store = svc.authorize_store_access(
        db, ctx=ctx, store_id=store_id, action="monitoring.pause"
    )
    state = svc.pause_monitoring(
        db, store=store, ctx=ctx, reason=body.reason if body else None
    )
    return MonitoringStateOut.model_validate(state)


@router.post(
    "/stores/{store_id}/monitoring/resume",
    response_model=MonitoringStateOut,
)
def resume_store_monitoring(
    store_id: uuid.UUID,
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
    body: MonitoringStateChangeRequest | None = None,
) -> MonitoringStateOut:
    """Resume proactive monitoring for a store."""
    svc = _service()
    store = svc.authorize_store_access(
        db, ctx=ctx, store_id=store_id, action="monitoring.resume"
    )
    state = svc.resume_monitoring(
        db, store=store, ctx=ctx, reason=body.reason if body else None
    )
    return MonitoringStateOut.model_validate(state)


@router.post(
    "/monitoring/scheduled-runs",
    response_model=MonitoringRunOut,
)
def trigger_scheduled_monitoring_run(
    body: ScheduledRunRequest,
    db: Annotated[Session, Depends(get_db)],
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_optional_bearer)],
    x_monitoring_schedule_token: Annotated[str | None, Header()] = None,
) -> MonitoringRunOut:
    """Authenticated internal endpoint for external CronJob / K8s CronJob scheduled runs."""
    svc = _service()
    ctx: AuthenticatedContext | None = None
    if credentials is not None and credentials.scheme.lower() == "bearer":
        ctx = get_current_context(credentials=credentials, db=db)

    run = svc.trigger_scheduled_run(
        db,
        organization_id=body.organization_id,
        store_id=body.store_id,
        idempotency_key=body.idempotency_key,
        activities=body.activities,
        ctx=ctx,
        schedule_token=x_monitoring_schedule_token,
    )
    return MonitoringRunOut.model_validate(run)


@router.get(
    "/stores/{store_id}/monitoring/findings",
    response_model=list[MonitoringFindingOut],
)
def list_store_monitoring_findings(
    store_id: uuid.UUID,
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
    status: FindingStatus | None = None,
    activity_id: MonitoringActivityId | None = None,
    severity: SeverityLevel | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> list[MonitoringFindingOut]:
    """List monitoring findings for a store."""
    svc = _service()
    store = svc.authorize_store_access(
        db, ctx=ctx, store_id=store_id, action="monitoring.findings_list"
    )
    findings = svc.list_findings(
        db,
        store=store,
        status=status,
        activity_id=activity_id,
        severity=severity,
        limit=limit,
        offset=offset,
    )
    return [MonitoringFindingOut.model_validate(f) for f in findings]


@router.get(
    "/stores/{store_id}/monitoring/findings/{finding_id}",
    response_model=MonitoringFindingOut,
)
def get_store_monitoring_finding(
    store_id: uuid.UUID,
    finding_id: uuid.UUID,
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
) -> MonitoringFindingOut:
    """Get detailed monitoring finding record."""
    svc = _service()
    store = svc.authorize_store_access(
        db, ctx=ctx, store_id=store_id, action="monitoring.finding_read"
    )
    finding = svc.get_finding(db, store=store, finding_id=finding_id)
    return MonitoringFindingOut.model_validate(finding)


@router.post(
    "/stores/{store_id}/monitoring/findings/{finding_id}/acknowledge",
    response_model=MonitoringFindingOut,
)
def acknowledge_monitoring_finding(
    store_id: uuid.UUID,
    finding_id: uuid.UUID,
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
    body: FindingActionRequest | None = None,
) -> MonitoringFindingOut:
    """Acknowledge an open monitoring finding."""
    svc = _service()
    store = svc.authorize_store_access(
        db, ctx=ctx, store_id=store_id, action="monitoring.finding_acknowledge"
    )
    finding = svc.transition_finding(
        db,
        store=store,
        finding_id=finding_id,
        target_status="acknowledged",
        ctx=ctx,
        note=body.note if body else None,
    )
    return MonitoringFindingOut.model_validate(finding)


@router.post(
    "/stores/{store_id}/monitoring/findings/{finding_id}/dismiss",
    response_model=MonitoringFindingOut,
)
def dismiss_monitoring_finding(
    store_id: uuid.UUID,
    finding_id: uuid.UUID,
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
    body: FindingActionRequest | None = None,
) -> MonitoringFindingOut:
    """Dismiss an open or acknowledged monitoring finding."""
    svc = _service()
    store = svc.authorize_store_access(
        db, ctx=ctx, store_id=store_id, action="monitoring.finding_dismiss"
    )
    finding = svc.transition_finding(
        db,
        store=store,
        finding_id=finding_id,
        target_status="dismissed",
        ctx=ctx,
        note=body.note if body else None,
    )
    return MonitoringFindingOut.model_validate(finding)


@router.post(
    "/stores/{store_id}/monitoring/findings/{finding_id}/resolve",
    response_model=MonitoringFindingOut,
)
def resolve_monitoring_finding(
    store_id: uuid.UUID,
    finding_id: uuid.UUID,
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
    body: FindingActionRequest | None = None,
) -> MonitoringFindingOut:
    """Manually resolve an open or acknowledged monitoring finding."""
    svc = _service()
    store = svc.authorize_store_access(
        db, ctx=ctx, store_id=store_id, action="monitoring.finding_resolve"
    )
    finding = svc.transition_finding(
        db,
        store=store,
        finding_id=finding_id,
        target_status="resolved",
        ctx=ctx,
        note=body.note if body else None,
    )
    return MonitoringFindingOut.model_validate(finding)


@router.get(
    "/stores/{store_id}/monitoring/priorities",
    response_model=PrioritizedIssuesResponse,
)
def get_store_monitoring_priorities(
    store_id: uuid.UUID,
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
    limit: int = Query(default=50, ge=1, le=200),
    include_tasks: bool = True,
) -> PrioritizedIssuesResponse:
    """Compute and return the deterministic MON-10 prioritized issue queue."""
    svc = _service()
    store = svc.authorize_store_access(
        db, ctx=ctx, store_id=store_id, action="monitoring.priorities_read"
    )
    return svc.get_prioritized_issues(
        db, store=store, include_tasks=include_tasks, limit=limit
    )


@router.get(
    "/stores/{store_id}/monitoring/policies",
    response_model=list[MonitoringPolicyEntryOut],
)
def list_store_monitoring_policies(
    store_id: uuid.UUID,
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
) -> list[MonitoringPolicyEntryOut]:
    """Return effective resolved monitoring policies for a store."""
    svc = _service()
    store = svc.authorize_store_access(
        db, ctx=ctx, store_id=store_id, action="monitoring.policies_read"
    )
    return svc.list_policies(db, store=store)


@router.put(
    "/stores/{store_id}/monitoring/policies/{policy_key}",
    response_model=MonitoringPolicyEntryOut,
)
def update_store_monitoring_policy(
    store_id: uuid.UUID,
    policy_key: MonitoringPolicyKey,
    body: MonitoringPolicyUpdateRequest,
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
) -> MonitoringPolicyEntryOut:
    """Update a store-scoped monitoring policy (Administrator only)."""
    svc = _service()
    store = svc.authorize_store_access(
        db, ctx=ctx, store_id=store_id, action="monitoring.policies_write"
    )
    return svc.update_policy(
        db, store=store, ctx=ctx, policy_key=policy_key, value=body.value
    )

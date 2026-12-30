"""FastAPI v1 routes for Phase 3 Workflow Definitions, Triggers & Executions (C.4)."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.core.deps import AuthenticatedContext, get_current_context, get_db, require_admin
from app.schemas.capability import PlannerCapabilityItem
from app.schemas.workflow import (
    WorkflowCancelRequest,
    WorkflowDefinitionCreate,
    WorkflowDefinitionRead,
    WorkflowExecutionDetailRead,
    WorkflowExecutionRead,
    WorkflowExecutionStepRead,
    WorkflowManualRunRequest,
    WorkflowManualRunResponse,
    WorkflowTriggerCreate,
    WorkflowTriggerRead,
    WorkflowTriggerUpdate,
)
from app.services.capability_registry_service import CapabilityRegistryService
from app.services.workflow_service import WorkflowForbiddenError, WorkflowService
from app.services.workflow_trigger_service import WorkflowTriggerService
from app.services.workflow_validator import WorkflowValidationResult

router = APIRouter(
    prefix="/workflows",
    tags=["workflows"],
    dependencies=[Depends(require_admin)],
)


@router.get("/capabilities", response_model=list[PlannerCapabilityItem])
def list_workflow_capabilities(
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
    store_id: uuid.UUID | None = None,
    department: str | None = None,
    capability_source: str | None = None,
) -> list[PlannerCapabilityItem]:
    """Return enabled, published, authorized capabilities for the Activity Builder."""
    if ctx.role != "Administrator" and store_id is not None and store_id != ctx.store_id:
        raise WorkflowForbiddenError("Cross-store capability discovery is forbidden.")
    target_store = store_id if ctx.role == "Administrator" else ctx.store_id
    return CapabilityRegistryService(db).list_for_planner(
        organization_id=ctx.organization_id,
        store_id=target_store,
        actor_role=ctx.role,
        department=department,
        capability_source=capability_source,
        executable_only=True,
    )


# ------------------------------------------------------------------
# Workflow Triggers (static prefix before /{workflow_id})
# ------------------------------------------------------------------


@router.get("/triggers", response_model=list[WorkflowTriggerRead])
def list_workflow_triggers(
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
    store_id: uuid.UUID | None = None,
    activity_definition_id: uuid.UUID | None = None,
    enabled_only: bool = False,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[WorkflowTriggerRead]:
    rows = WorkflowTriggerService(db).list_triggers(
        ctx,
        store_id=store_id,
        activity_definition_id=activity_definition_id,
        enabled_only=enabled_only,
        limit=limit,
        offset=offset,
    )
    return [WorkflowTriggerRead.model_validate(r) for r in rows]


@router.post(
    "/triggers",
    response_model=WorkflowTriggerRead,
    status_code=status.HTTP_201_CREATED,
)
def create_workflow_trigger(
    body: WorkflowTriggerCreate,
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
) -> WorkflowTriggerRead:
    trig = WorkflowTriggerService(db).create_trigger(
        ctx,
        activity_definition_id=body.activity_definition_id,
        workflow_definition_id=body.workflow_definition_id,
        trigger_type=body.trigger_type,
        store_id=body.store_id,
        is_enabled=body.is_enabled,
        schedule_cron=body.schedule_cron,
        schedule_clock_mode=body.schedule_clock_mode,
        event_type=body.event_type,
        event_filter_json=body.event_filter_json,
        default_input_json=body.default_input_json,
        cooldown_seconds=body.cooldown_seconds,
    )
    db.refresh(trig)
    db.commit()
    return WorkflowTriggerRead.model_validate(trig)


@router.patch("/triggers/{trigger_id}", response_model=WorkflowTriggerRead)
def update_workflow_trigger(
    trigger_id: uuid.UUID,
    body: WorkflowTriggerUpdate,
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
) -> WorkflowTriggerRead:
    trig = WorkflowTriggerService(db).update_trigger(
        ctx,
        trigger_id,
        workflow_definition_id=body.workflow_definition_id,
        schedule_cron=body.schedule_cron,
        cooldown_seconds=body.cooldown_seconds,
        event_filter_json=body.event_filter_json,
        default_input_json=body.default_input_json,
    )
    db.refresh(trig)
    db.commit()
    return WorkflowTriggerRead.model_validate(trig)


@router.post("/triggers/{trigger_id}/enable", response_model=WorkflowTriggerRead)
def enable_workflow_trigger(
    trigger_id: uuid.UUID,
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
) -> WorkflowTriggerRead:
    trig = WorkflowTriggerService(db).set_trigger_enabled(ctx, trigger_id, enabled=True)
    db.refresh(trig)
    db.commit()
    return WorkflowTriggerRead.model_validate(trig)


@router.post("/triggers/{trigger_id}/disable", response_model=WorkflowTriggerRead)
def disable_workflow_trigger(
    trigger_id: uuid.UUID,
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
) -> WorkflowTriggerRead:
    trig = WorkflowTriggerService(db).set_trigger_enabled(ctx, trigger_id, enabled=False)
    db.refresh(trig)
    db.commit()
    return WorkflowTriggerRead.model_validate(trig)


# ------------------------------------------------------------------
# Workflow Executions (static prefix before /{workflow_id})
# ------------------------------------------------------------------


@router.get("/executions", response_model=list[WorkflowExecutionRead])
def list_workflow_executions(
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
    store_id: uuid.UUID | None = None,
    exec_status: str | None = Query(default=None, alias="status"),
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[WorkflowExecutionRead]:
    rows = WorkflowService(db).list_executions(
        ctx, store_id=store_id, exec_status=exec_status, limit=limit, offset=offset
    )
    return [WorkflowExecutionRead.model_validate(r) for r in rows]


@router.get("/executions/{execution_id}", response_model=WorkflowExecutionDetailRead)
def get_workflow_execution(
    execution_id: uuid.UUID,
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
) -> WorkflowExecutionDetailRead:
    svc = WorkflowService(db)
    exe = svc.get_execution(ctx, execution_id)
    steps = svc.repo.list_steps_for_execution(exe.id)
    base = WorkflowExecutionRead.model_validate(exe).model_dump()
    return WorkflowExecutionDetailRead(
        **base,
        steps=[WorkflowExecutionStepRead.model_validate(s) for s in steps],
    )


@router.get(
    "/executions/{execution_id}/steps/{step_id}",
    response_model=WorkflowExecutionStepRead,
)
def get_workflow_execution_step(
    execution_id: uuid.UUID,
    step_id: uuid.UUID,
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
) -> WorkflowExecutionStepRead:
    step = WorkflowService(db).get_execution_step(ctx, execution_id, step_id)
    return WorkflowExecutionStepRead.model_validate(step)


@router.post("/executions/{execution_id}/cancel", response_model=WorkflowExecutionRead)
def cancel_workflow_execution(
    execution_id: uuid.UUID,
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
    body: WorkflowCancelRequest | None = None,
) -> WorkflowExecutionRead:
    exe = WorkflowService(db).cancel_execution(
        ctx, execution_id, reason=body.reason if body else None
    )
    db.refresh(exe)
    db.commit()
    return WorkflowExecutionRead.model_validate(exe)


# ------------------------------------------------------------------
# Workflow Definitions
# ------------------------------------------------------------------


@router.get("", response_model=list[WorkflowDefinitionRead])
def list_workflows(
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
    store_id: uuid.UUID | None = None,
    workflow_key: str | None = None,
    wf_status: str | None = Query(default=None, alias="status"),
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[WorkflowDefinitionRead]:
    rows = WorkflowService(db).list_definitions(
        ctx,
        store_id=store_id,
        workflow_key=workflow_key,
        wf_status=wf_status,
        limit=limit,
        offset=offset,
    )
    return [WorkflowDefinitionRead.model_validate(r) for r in rows]


@router.post(
    "",
    response_model=WorkflowDefinitionRead,
    status_code=status.HTTP_201_CREATED,
)
def create_workflow_draft(
    body: WorkflowDefinitionCreate,
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
) -> WorkflowDefinitionRead:
    wf = WorkflowService(db).create_draft(
        ctx,
        workflow_key=body.workflow_key,
        steps_spec_json=body.steps_spec_json,
        retry_policy_json=body.retry_policy_json,
        max_parallel_steps=body.max_parallel_steps,
        store_id=body.store_id,
        activity_version_id=body.activity_version_id,
    )
    db.refresh(wf)
    db.commit()
    return WorkflowDefinitionRead.model_validate(wf)


@router.get("/{workflow_id}", response_model=WorkflowDefinitionRead)
def get_workflow(
    workflow_id: uuid.UUID,
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
) -> WorkflowDefinitionRead:
    wf = WorkflowService(db).get_definition(ctx, workflow_id)
    return WorkflowDefinitionRead.model_validate(wf)


@router.post("/{workflow_id}/validate", response_model=WorkflowValidationResult)
def validate_workflow(
    workflow_id: uuid.UUID,
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
) -> WorkflowValidationResult:
    return WorkflowService(db).validate_definition(ctx, workflow_id)


@router.post("/{workflow_id}/publish", response_model=WorkflowDefinitionRead)
def publish_workflow(
    workflow_id: uuid.UUID,
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
) -> WorkflowDefinitionRead:
    wf = WorkflowService(db).publish_definition(ctx, workflow_id)
    db.refresh(wf)
    db.commit()
    return WorkflowDefinitionRead.model_validate(wf)


@router.post("/{workflow_id}/disable", response_model=WorkflowDefinitionRead)
def disable_workflow(
    workflow_id: uuid.UUID,
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
) -> WorkflowDefinitionRead:
    wf = WorkflowService(db).set_definition_status(ctx, workflow_id, target_status="disabled")
    db.refresh(wf)
    db.commit()
    return WorkflowDefinitionRead.model_validate(wf)


@router.post("/{workflow_id}/archive", response_model=WorkflowDefinitionRead)
def archive_workflow(
    workflow_id: uuid.UUID,
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
) -> WorkflowDefinitionRead:
    wf = WorkflowService(db).set_definition_status(ctx, workflow_id, target_status="archived")
    db.refresh(wf)
    db.commit()
    return WorkflowDefinitionRead.model_validate(wf)


@router.post(
    "/{workflow_id}/run",
    response_model=WorkflowManualRunResponse,
    status_code=status.HTTP_201_CREATED,
)
def run_workflow_manually(
    workflow_id: uuid.UUID,
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
    body: WorkflowManualRunRequest | None = None,
) -> WorkflowManualRunResponse:
    req = body or WorkflowManualRunRequest()
    exe, deduplicated = WorkflowService(db).start_manual_execution(
        ctx,
        workflow_id,
        store_id=req.store_id,
        input_context=req.input_context_json,
        idempotency_key=req.idempotency_key,
        concurrency_key=req.concurrency_key,
    )
    db.refresh(exe)
    db.commit()
    return WorkflowManualRunResponse(
        execution=WorkflowExecutionRead.model_validate(exe),
        deduplicated=deduplicated,
    )


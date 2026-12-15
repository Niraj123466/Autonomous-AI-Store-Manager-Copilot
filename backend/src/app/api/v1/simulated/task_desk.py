"""Thin Task & Service Desk API endpoints under /api/v1/sim/stores/{store_id}/desk."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.adapters.simulated.task_desk_adapter import SimulatedTaskServiceDeskAdapter
from app.core.deps import AuthenticatedContext, get_db, require_store_scope
from app.schemas.simulated.task_desk import (
    CustomerComplaintCreate,
    CustomerComplaintOut,
    OperationalTaskCreate,
    OperationalTaskOut,
    OperationalTaskUpdate,
    ServiceTicketCreate,
    ServiceTicketOut,
    ServiceTicketUpdate,
)

router = APIRouter(prefix="/sim/stores/{store_id}/desk", tags=["sim-desk"])


@router.get("/tasks", response_model=list[OperationalTaskOut])
def list_tasks(
    store_id: uuid.UUID,
    _ctx: Annotated[AuthenticatedContext, Depends(require_store_scope)],
    db: Annotated[Session, Depends(get_db)],
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    priority: Annotated[str | None, Query()] = None,
    overdue_only: Annotated[bool, Query()] = False,
) -> list[dict[str, object]]:
    return SimulatedTaskServiceDeskAdapter(db).list_tasks(
        store_id=store_id, status=status_filter, priority=priority, overdue_only=overdue_only
    )


@router.post("/tasks", response_model=OperationalTaskOut, status_code=status.HTTP_201_CREATED)
def create_task(
    store_id: uuid.UUID,
    payload: OperationalTaskCreate,
    ctx: Annotated[AuthenticatedContext, Depends(require_store_scope)],
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, object]:
    res = SimulatedTaskServiceDeskAdapter(db).create_task(
        store_id=store_id,
        task_ref=payload.task_ref,
        title=payload.title,
        description=payload.description,
        priority=payload.priority,
        due_at=payload.due_at,
        assigned_employee_id=payload.assigned_employee_id,
        actor_user_id=ctx.user_id,
        actor_role=ctx.role,
    )
    db.commit()
    return res


@router.patch("/tasks/{task_id}", response_model=OperationalTaskOut)
def update_task(
    store_id: uuid.UUID,
    task_id: uuid.UUID,
    payload: OperationalTaskUpdate,
    ctx: Annotated[AuthenticatedContext, Depends(require_store_scope)],
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, object]:
    res = SimulatedTaskServiceDeskAdapter(db).update_task(
        store_id=store_id,
        task_id=task_id,
        status=payload.status,
        priority=payload.priority,
        assigned_employee_id=payload.assigned_employee_id,
        escalate=payload.escalate,
        actor_user_id=ctx.user_id,
        actor_role=ctx.role,
    )
    db.commit()
    return res


@router.get("/complaints", response_model=list[CustomerComplaintOut])
def list_complaints(
    store_id: uuid.UUID,
    _ctx: Annotated[AuthenticatedContext, Depends(require_store_scope)],
    db: Annotated[Session, Depends(get_db)],
) -> list[dict[str, object]]:
    return SimulatedTaskServiceDeskAdapter(db).list_complaints(store_id=store_id)


@router.post(
    "/complaints",
    response_model=CustomerComplaintOut,
    status_code=status.HTTP_201_CREATED,
)
def record_complaint(
    store_id: uuid.UUID,
    payload: CustomerComplaintCreate,
    ctx: Annotated[AuthenticatedContext, Depends(require_store_scope)],
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, object]:
    res = SimulatedTaskServiceDeskAdapter(db).record_complaint(
        store_id=store_id,
        complaint_ref=payload.complaint_ref,
        category=payload.category,
        description=payload.description,
        severity=payload.severity,
        customer_name=payload.customer_name,
        reported_at=payload.reported_at,
        actor_user_id=ctx.user_id,
        actor_role=ctx.role,
    )
    db.commit()
    return res


@router.get("/tickets", response_model=list[ServiceTicketOut])
def list_tickets(
    store_id: uuid.UUID,
    _ctx: Annotated[AuthenticatedContext, Depends(require_store_scope)],
    db: Annotated[Session, Depends(get_db)],
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    priority: Annotated[str | None, Query()] = None,
) -> list[dict[str, object]]:
    return SimulatedTaskServiceDeskAdapter(db).list_tickets(
        store_id=store_id, status=status_filter, priority=priority
    )


@router.post("/tickets", response_model=ServiceTicketOut, status_code=status.HTTP_201_CREATED)
def create_ticket(
    store_id: uuid.UUID,
    payload: ServiceTicketCreate,
    ctx: Annotated[AuthenticatedContext, Depends(require_store_scope)],
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, object]:
    res = SimulatedTaskServiceDeskAdapter(db).create_ticket(
        store_id=store_id,
        ticket_ref=payload.ticket_ref,
        title=payload.title,
        priority=payload.priority,
        assigned_queue=payload.assigned_queue,
        sla_due_at=payload.sla_due_at,
        complaint_id=payload.complaint_id,
        assigned_employee_id=payload.assigned_employee_id,
        actor_user_id=ctx.user_id,
        actor_role=ctx.role,
    )
    db.commit()
    return res


@router.patch("/tickets/{ticket_id}", response_model=ServiceTicketOut)
def update_ticket(
    store_id: uuid.UUID,
    ticket_id: uuid.UUID,
    payload: ServiceTicketUpdate,
    ctx: Annotated[AuthenticatedContext, Depends(require_store_scope)],
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, object]:
    res = SimulatedTaskServiceDeskAdapter(db).update_ticket(
        store_id=store_id,
        ticket_id=ticket_id,
        status=payload.status,
        priority=payload.priority,
        assigned_queue=payload.assigned_queue,
        assigned_employee_id=payload.assigned_employee_id,
        actor_user_id=ctx.user_id,
        actor_role=ctx.role,
    )
    db.commit()
    return res

"""Thin HR API endpoints under /api/v1/sim/stores/{store_id}/hr."""

import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.adapters.simulated.hr_adapter import SimulatedHRAdapter
from app.core.deps import AuthenticatedContext, get_db, require_store_scope
from app.schemas.simulated.hr import (
    EmployeeAvailabilityOut,
    EmployeeShiftCreate,
    EmployeeShiftOut,
    EmployeeShiftStatusUpdate,
    ShiftCoverageOut,
)

router = APIRouter(prefix="/sim/stores/{store_id}/hr", tags=["sim-hr"])


@router.get("/shifts", response_model=list[EmployeeShiftOut])
def list_shifts(
    store_id: uuid.UUID,
    _ctx: Annotated[AuthenticatedContext, Depends(require_store_scope)],
    db: Annotated[Session, Depends(get_db)],
    shift_date: Annotated[date | None, Query()] = None,
) -> list[dict[str, object]]:
    return SimulatedHRAdapter(db).list_shifts(store_id=store_id, shift_date=shift_date)


@router.post("/shifts", response_model=EmployeeShiftOut, status_code=status.HTTP_201_CREATED)
def create_shift(
    store_id: uuid.UUID,
    payload: EmployeeShiftCreate,
    ctx: Annotated[AuthenticatedContext, Depends(require_store_scope)],
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, object]:
    res = SimulatedHRAdapter(db).create_shift(
        store_id=store_id,
        employee_id=payload.employee_id,
        shift_date=payload.shift_date,
        start_time=payload.start_time,
        end_time=payload.end_time,
        role_required=payload.role_required,
        actor_user_id=ctx.user_id,
        actor_role=ctx.role,
    )
    db.commit()
    return res


@router.patch("/shifts/{shift_id}/status", response_model=EmployeeShiftOut)
def update_shift_status(
    store_id: uuid.UUID,
    shift_id: uuid.UUID,
    payload: EmployeeShiftStatusUpdate,
    ctx: Annotated[AuthenticatedContext, Depends(require_store_scope)],
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, object]:
    res = SimulatedHRAdapter(db).update_shift_status(
        store_id=store_id,
        shift_id=shift_id,
        new_status=payload.status,
        actor_user_id=ctx.user_id,
        actor_role=ctx.role,
    )
    db.commit()
    return res


@router.get("/availability", response_model=list[EmployeeAvailabilityOut])
def list_availability(
    store_id: uuid.UUID,
    _ctx: Annotated[AuthenticatedContext, Depends(require_store_scope)],
    db: Annotated[Session, Depends(get_db)],
    available_date: Annotated[date | None, Query()] = None,
) -> list[dict[str, object]]:
    return SimulatedHRAdapter(db).list_availability(
        store_id=store_id, available_date=available_date
    )


@router.get("/coverage", response_model=list[ShiftCoverageOut])
def get_coverage_report(
    store_id: uuid.UUID,
    _ctx: Annotated[AuthenticatedContext, Depends(require_store_scope)],
    db: Annotated[Session, Depends(get_db)],
    shift_date: Annotated[date, Query()],
) -> list[dict[str, object]]:
    return SimulatedHRAdapter(db).get_coverage_report(store_id=store_id, shift_date=shift_date)

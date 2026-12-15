"""Thin Simulated Clock & Event Replay endpoints under /api/v1/sim/stores/{store_id}/simulation."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.core.deps import AuthenticatedContext, get_db, require_admin, require_store_scope
from app.schemas.simulated.simulation import (
    ClockAdvanceRequest,
    ClockResetRequest,
    EventReplayRequest,
    EventReplayResultOut,
    SimulatedClockOut,
    SimulatedEventBatchCreate,
    SimulatedEventOut,
)
from app.services import event_replay_service, simulated_clock_service

router = APIRouter(prefix="/sim/stores/{store_id}/simulation", tags=["sim-clock-replay"])


@router.get("/clock", response_model=SimulatedClockOut)
def get_clock(
    store_id: uuid.UUID,
    _ctx: Annotated[AuthenticatedContext, Depends(require_store_scope)],
    db: Annotated[Session, Depends(get_db)],
) -> SimulatedClockOut:
    clock = simulated_clock_service.get_or_create_clock(db, store_id)
    db.commit()
    return SimulatedClockOut.model_validate(clock, from_attributes=True)


@router.post("/clock/advance", response_model=SimulatedClockOut)
def advance_clock(
    store_id: uuid.UUID,
    payload: ClockAdvanceRequest,
    ctx: Annotated[AuthenticatedContext, Depends(require_admin)],
    _scope: Annotated[AuthenticatedContext, Depends(require_store_scope)],
    db: Annotated[Session, Depends(get_db)],
) -> SimulatedClockOut:
    clock = simulated_clock_service.advance_clock(
        db,
        store_id=store_id,
        seconds=payload.seconds,
        target_time=payload.target_time,
        actor_user_id=ctx.user_id,
        actor_role=ctx.role,
    )
    db.commit()
    return SimulatedClockOut.model_validate(clock, from_attributes=True)


@router.post("/clock/reset", response_model=SimulatedClockOut)
def reset_clock(
    store_id: uuid.UUID,
    payload: ClockResetRequest,
    ctx: Annotated[AuthenticatedContext, Depends(require_admin)],
    _scope: Annotated[AuthenticatedContext, Depends(require_store_scope)],
    db: Annotated[Session, Depends(get_db)],
) -> SimulatedClockOut:
    clock = simulated_clock_service.reset_clock(
        db,
        store_id=store_id,
        target_time=payload.target_time,
        actor_user_id=ctx.user_id,
        actor_role=ctx.role,
    )
    db.commit()
    return SimulatedClockOut.model_validate(clock, from_attributes=True)


@router.get("/events", response_model=list[SimulatedEventOut])
def list_events(
    store_id: uuid.UUID,
    _ctx: Annotated[AuthenticatedContext, Depends(require_store_scope)],
    db: Annotated[Session, Depends(get_db)],
    status_filter: Annotated[str | None, Query(alias="status")] = None,
) -> list[SimulatedEventOut]:
    rows = event_replay_service.list_events(db, store_id=store_id, status=status_filter)
    return [SimulatedEventOut.model_validate(r, from_attributes=True) for r in rows]


@router.post(
    "/events",
    response_model=list[SimulatedEventOut],
    status_code=status.HTTP_201_CREATED,
)
def register_events(
    store_id: uuid.UUID,
    payload: SimulatedEventBatchCreate,
    ctx: Annotated[AuthenticatedContext, Depends(require_admin)],
    _scope: Annotated[AuthenticatedContext, Depends(require_store_scope)],
    db: Annotated[Session, Depends(get_db)],
) -> list[SimulatedEventOut]:
    rows, _skipped = event_replay_service.register_events(
        db,
        store_id=store_id,
        events=[e.model_dump() for e in payload.events],
        actor_user_id=ctx.user_id,
        actor_role=ctx.role,
    )
    db.commit()
    return [SimulatedEventOut.model_validate(r, from_attributes=True) for r in rows]


@router.post("/events/replay", response_model=EventReplayResultOut)
def replay_events(
    store_id: uuid.UUID,
    payload: EventReplayRequest,
    ctx: Annotated[AuthenticatedContext, Depends(require_admin)],
    _scope: Annotated[AuthenticatedContext, Depends(require_store_scope)],
    db: Annotated[Session, Depends(get_db)],
) -> EventReplayResultOut:
    result = event_replay_service.replay_events(
        db,
        store_id=store_id,
        target_time=payload.target_time,
        actor_user_id=ctx.user_id,
        actor_role=ctx.role,
    )
    db.commit()
    return EventReplayResultOut(
        processed_count=result["processed_count"],
        skipped_duplicate_count=result["skipped_duplicate_count"],
        failed_count=result["failed_count"],
        out_of_order_count=result["out_of_order_count"],
        final_sim_time=result["final_sim_time"],
        events=[
            SimulatedEventOut.model_validate(e, from_attributes=True)
            for e in result["events"]
        ],
    )

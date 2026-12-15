"""Per-store Simulated Clock service (PLAT-05)."""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.exceptions import DomainValidationError
from app.models.simulation import SimulatedClock
from app.models.store import Store
from app.services import audit_service

DEFAULT_INITIAL_SIM_TIME = datetime(2026, 12, 16, 8, 0, 0, tzinfo=UTC)


def get_or_create_clock(db: Session, store_id: uuid.UUID) -> SimulatedClock:
    """Return the store's SimulatedClock, initializing it deterministically if absent."""
    clock = db.scalar(select(SimulatedClock).where(SimulatedClock.store_id == store_id))
    if clock is not None:
        return clock

    store = db.scalar(select(Store).where(Store.id == store_id))
    timezone_name = store.timezone if store is not None else "UTC"
    clock = SimulatedClock(
        store_id=store_id,
        current_sim_time=DEFAULT_INITIAL_SIM_TIME,
        timezone=timezone_name,
        updated_at=DEFAULT_INITIAL_SIM_TIME,
    )
    db.add(clock)
    db.flush()
    return clock


def get_current_time(db: Session, store_id: uuid.UUID) -> datetime:
    """Return the current simulated business timestamp for a store."""
    return get_or_create_clock(db, store_id).current_sim_time


def advance_clock(
    db: Session,
    *,
    store_id: uuid.UUID,
    seconds: int | None = None,
    target_time: datetime | None = None,
    actor_user_id: uuid.UUID | None = None,
    actor_role: str | None = None,
) -> SimulatedClock:
    """Advance the store's simulated clock forward by seconds or to a future target_time."""
    if (seconds is None and target_time is None) or (
        seconds is not None and target_time is not None
    ):
        raise DomainValidationError("Provide exactly one of 'seconds' or 'target_time'.")

    clock = get_or_create_clock(db, store_id)
    previous_time = clock.current_sim_time

    if seconds is not None:
        if seconds <= 0:
            raise DomainValidationError("Clock advance 'seconds' must be greater than 0.")
        new_time = previous_time + timedelta(seconds=seconds)
    else:
        assert target_time is not None
        if target_time.tzinfo is None:
            target_time = target_time.replace(tzinfo=UTC)
        if target_time <= previous_time:
            raise DomainValidationError(
                "Target simulated time must be strictly after the current simulated time."
            )
        new_time = target_time

    clock.current_sim_time = new_time
    clock.last_advanced_by_user_id = actor_user_id
    clock.updated_at = new_time
    db.flush()

    store = db.scalar(select(Store).where(Store.id == store_id))
    audit_service.record_event(
        db,
        event_type="simulation.clock_advanced",
        outcome="success",
        visibility_scope="store_policy_permitted",
        organization_id=store.organization_id if store else None,
        store_id=store_id,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        target_type="simulated_clock",
        target_id=str(clock.id),
        details={
            "previous_time": previous_time.isoformat(),
            "new_time": new_time.isoformat(),
        },
    )
    return clock


def reset_clock(
    db: Session,
    *,
    store_id: uuid.UUID,
    target_time: datetime,
    actor_user_id: uuid.UUID | None = None,
    actor_role: str | None = None,
) -> SimulatedClock:
    """Explicitly reset the store's simulated clock for deterministic test setup."""
    if target_time.tzinfo is None:
        target_time = target_time.replace(tzinfo=UTC)

    clock = get_or_create_clock(db, store_id)
    previous_time = clock.current_sim_time
    clock.current_sim_time = target_time
    clock.last_advanced_by_user_id = actor_user_id
    clock.updated_at = target_time
    db.flush()

    store = db.scalar(select(Store).where(Store.id == store_id))
    audit_service.record_event(
        db,
        event_type="simulation.clock_reset",
        outcome="success",
        visibility_scope="admin_only",
        organization_id=store.organization_id if store else None,
        store_id=store_id,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        target_type="simulated_clock",
        target_id=str(clock.id),
        details={
            "previous_time": previous_time.isoformat(),
            "new_time": target_time.isoformat(),
        },
    )
    return clock


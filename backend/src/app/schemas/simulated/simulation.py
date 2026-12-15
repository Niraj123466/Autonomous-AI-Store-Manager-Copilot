"""Pydantic schemas for Simulated Clock and Timestamped Event Replay."""

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from app.schemas.common import StrictRequestModel


class SimulatedClockOut(BaseModel):
    id: uuid.UUID
    store_id: uuid.UUID
    current_sim_time: datetime
    timezone: str
    last_advanced_by_user_id: uuid.UUID | None
    updated_at: datetime


class ClockAdvanceRequest(StrictRequestModel):
    seconds: int | None = Field(default=None, gt=0)
    target_time: datetime | None = None


class ClockResetRequest(StrictRequestModel):
    target_time: datetime


class SimulatedEventCreate(StrictRequestModel):
    event_key: str = Field(min_length=1, max_length=128)
    event_type: str = Field(min_length=1, max_length=64)
    scheduled_at: datetime
    payload: dict[str, Any] = Field(default_factory=dict)


class SimulatedEventBatchCreate(StrictRequestModel):
    events: list[SimulatedEventCreate] = Field(min_length=1)


class SimulatedEventOut(BaseModel):
    id: uuid.UUID
    store_id: uuid.UUID
    event_key: str
    event_type: str
    scheduled_at: datetime
    payload_json: dict[str, Any]
    status: str
    is_out_of_order: bool
    processed_at: datetime | None
    error_message: str | None


class EventReplayRequest(StrictRequestModel):
    target_time: datetime | None = None


class EventReplayResultOut(BaseModel):
    processed_count: int
    skipped_duplicate_count: int
    failed_count: int
    out_of_order_count: int
    final_sim_time: datetime
    events: list[SimulatedEventOut]


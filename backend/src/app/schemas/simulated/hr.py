"""Pydantic schemas for Simulated HR."""

import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.common import StrictRequestModel


class EmployeeShiftCreate(StrictRequestModel):
    employee_id: uuid.UUID
    shift_date: date
    start_time: datetime
    end_time: datetime
    role_required: str = Field(min_length=1, max_length=128)


class EmployeeShiftStatusUpdate(StrictRequestModel):
    status: Literal["completed", "absent", "cancelled"]


class EmployeeShiftOut(BaseModel):
    id: uuid.UUID
    store_id: uuid.UUID
    employee_id: uuid.UUID
    shift_date: date
    start_time: datetime
    end_time: datetime
    role_required: str
    status: str


class EmployeeAvailabilityOut(BaseModel):
    id: uuid.UUID
    store_id: uuid.UUID
    employee_id: uuid.UUID
    available_date: date
    start_time: datetime
    end_time: datetime
    is_available: bool


class ShiftCoverageOut(BaseModel):
    shift_date: date
    window_start: datetime
    window_end: datetime
    role_required: str
    required_count: int
    scheduled_count: int
    shortfall: int


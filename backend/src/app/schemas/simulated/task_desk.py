"""Pydantic schemas for Simulated Task & Service Desk."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.common import StrictRequestModel

PriorityLiteral = Literal["low", "medium", "high", "critical"]


class OperationalTaskCreate(StrictRequestModel):
    task_ref: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=255)
    description: str = Field(min_length=1)
    priority: PriorityLiteral
    due_at: datetime
    assigned_employee_id: uuid.UUID | None = None


class OperationalTaskUpdate(StrictRequestModel):
    status: Literal["open", "in_progress", "completed", "cancelled"] | None = None
    priority: PriorityLiteral | None = None
    assigned_employee_id: uuid.UUID | None = None
    escalate: bool = False


class OperationalTaskOut(BaseModel):
    id: uuid.UUID
    store_id: uuid.UUID
    task_ref: str
    title: str
    description: str
    assigned_employee_id: uuid.UUID | None
    priority: str
    status: str
    due_at: datetime
    escalation_level: int
    escalated_at: datetime | None
    created_at: datetime
    updated_at: datetime


class CustomerComplaintCreate(StrictRequestModel):
    complaint_ref: str = Field(min_length=1, max_length=64)
    category: str = Field(min_length=1, max_length=64)
    description: str = Field(min_length=1)
    severity: PriorityLiteral
    customer_name: str | None = Field(default=None, max_length=255)
    reported_at: datetime | None = None


class CustomerComplaintOut(BaseModel):
    id: uuid.UUID
    store_id: uuid.UUID
    complaint_ref: str
    customer_name: str | None
    category: str
    description: str
    severity: str
    reported_at: datetime


class ServiceTicketCreate(StrictRequestModel):
    ticket_ref: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=255)
    priority: PriorityLiteral
    assigned_queue: str = Field(min_length=1, max_length=64)
    sla_due_at: datetime
    complaint_id: uuid.UUID | None = None
    assigned_employee_id: uuid.UUID | None = None


class ServiceTicketUpdate(StrictRequestModel):
    status: Literal["open", "in_progress", "escalated", "resolved", "closed"] | None = None
    priority: PriorityLiteral | None = None
    assigned_queue: str | None = Field(default=None, max_length=64)
    assigned_employee_id: uuid.UUID | None = None


class ServiceTicketOut(BaseModel):
    id: uuid.UUID
    store_id: uuid.UUID
    ticket_ref: str
    complaint_id: uuid.UUID | None
    title: str
    priority: str
    status: str
    assigned_queue: str
    assigned_employee_id: uuid.UUID | None
    sla_due_at: datetime
    created_at: datetime
    updated_at: datetime


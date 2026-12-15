"""Pydantic schemas for Simulated ERP."""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.common import StrictRequestModel


class SupplierOut(BaseModel):
    id: uuid.UUID
    store_id: uuid.UUID
    supplier_code: str
    name: str
    contact_email: str | None
    lead_time_days: int
    is_active: bool


class PurchaseRequisitionCreate(StrictRequestModel):
    requisition_ref: str = Field(min_length=1, max_length=64)
    sku_id: uuid.UUID
    supplier_id: uuid.UUID
    requested_quantity: int = Field(gt=0)
    reason: str = Field(min_length=1)


class PurchaseRequisitionStatusUpdate(StrictRequestModel):
    status: Literal["approved", "rejected", "converted", "cancelled"]


class PurchaseRequisitionOut(BaseModel):
    id: uuid.UUID
    store_id: uuid.UUID
    requisition_ref: str
    sku_id: uuid.UUID
    supplier_id: uuid.UUID
    requested_quantity: int
    reason: str
    status: str
    requested_at: datetime
    updated_at: datetime


class PurchaseOrderCreate(StrictRequestModel):
    po_number: str = Field(min_length=1, max_length=64)
    supplier_id: uuid.UUID
    sku_id: uuid.UUID
    ordered_quantity: int = Field(gt=0)
    unit_cost: Decimal = Field(ge=0)
    expected_delivery_at: datetime
    requisition_id: uuid.UUID | None = None


class PurchaseOrderStatusUpdate(StrictRequestModel):
    status: Literal["in_transit", "received", "overdue", "cancelled"]
    target_warehouse_id: uuid.UUID | None = None


class PurchaseOrderOut(BaseModel):
    id: uuid.UUID
    store_id: uuid.UUID
    po_number: str
    requisition_id: uuid.UUID | None
    supplier_id: uuid.UUID
    sku_id: uuid.UUID
    ordered_quantity: int
    unit_cost: Decimal
    status: str
    ordered_at: datetime
    expected_delivery_at: datetime
    received_at: datetime | None
    updated_at: datetime


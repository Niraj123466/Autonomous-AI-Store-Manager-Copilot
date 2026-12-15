"""Pydantic schemas for Simulated WMS."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.common import StrictRequestModel


class InventoryBalanceOut(BaseModel):
    id: uuid.UUID
    store_id: uuid.UUID
    warehouse_id: uuid.UUID
    sku_id: uuid.UUID
    backroom_quantity: int
    shelf_quantity: int
    reserved_quantity: int
    on_hand_quantity: int
    available_quantity: int
    updated_at: datetime


class StockMovementOut(BaseModel):
    id: uuid.UUID
    store_id: uuid.UUID
    sku_id: uuid.UUID
    from_warehouse_id: uuid.UUID | None
    to_warehouse_id: uuid.UUID | None
    movement_type: str
    quantity_delta: int
    reference_id: str | None
    reason: str
    occurred_at: datetime


class ReplenishmentRequest(StrictRequestModel):
    warehouse_id: uuid.UUID
    sku_id: uuid.UUID
    quantity: int = Field(gt=0)
    reason: str = Field(min_length=1)
    reference_id: str | None = None


class TransferRequest(StrictRequestModel):
    from_warehouse_id: uuid.UUID
    to_warehouse_id: uuid.UUID
    sku_id: uuid.UUID
    quantity: int = Field(gt=0)
    reason: str = Field(min_length=1)
    reference_id: str | None = None


class InventoryAdjustmentRequest(StrictRequestModel):
    warehouse_id: uuid.UUID
    sku_id: uuid.UUID
    quantity_delta: int
    location: Literal["backroom", "shelf"]
    reason: str = Field(min_length=1)
    reference_id: str | None = None


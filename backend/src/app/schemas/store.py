"""Pydantic v2 response schemas for store-scoped operational read endpoints."""

import uuid
from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict


class StoreDetail(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    code: str
    name: str
    timezone: str
    is_active: bool


class StoreListResponse(BaseModel):
    items: list[StoreDetail]


class WarehouseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    store_id: uuid.UUID
    code: str
    name: str
    warehouse_type: str


class WarehouseListResponse(BaseModel):
    items: list[WarehouseOut]


class SkuOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    store_id: uuid.UUID
    sku_code: str
    name: str
    category: str
    unit_price: Decimal
    reorder_level: int


class SkuListResponse(BaseModel):
    items: list[SkuOut]


class EmployeeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    store_id: uuid.UUID
    employee_code: str
    full_name: str
    job_role: str
    is_active: bool


class EmployeeListResponse(BaseModel):
    items: list[EmployeeOut]


class SalesRecordOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    store_id: uuid.UUID
    sku_id: uuid.UUID
    sale_date: date
    external_ref: str
    quantity: int
    total_amount: Decimal


class SalesListResponse(BaseModel):
    items: list[SalesRecordOut]
    days_covered: int


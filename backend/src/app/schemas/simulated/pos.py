"""Pydantic schemas for Simulated POS."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.common import StrictRequestModel


class POSTransactionItemIn(StrictRequestModel):
    sku_id: uuid.UUID
    quantity: int = Field(gt=0)
    unit_price: Decimal | None = Field(default=None, ge=0)


class POSTransactionCreate(StrictRequestModel):
    transaction_ref: str = Field(min_length=1, max_length=64)
    transaction_type: Literal["sale", "return"]
    items: list[POSTransactionItemIn] = Field(min_length=1)
    occurred_at: datetime | None = None
    notes: str | None = None


class POSTransactionItemOut(BaseModel):
    id: uuid.UUID
    sku_id: uuid.UUID
    quantity: int
    unit_price: Decimal
    line_total: Decimal


class POSTransactionOut(BaseModel):
    id: uuid.UUID
    store_id: uuid.UUID
    transaction_ref: str
    transaction_type: str
    occurred_at: datetime
    total_amount: Decimal
    notes: str | None
    items: list[POSTransactionItemOut]


class DailySalesSummaryOut(BaseModel):
    sale_date: date
    gross_sales_amount: Decimal
    returns_amount: Decimal
    net_sales_amount: Decimal
    target_amount: Decimal | None
    variance: Decimal | None
    shortfall_pct: Decimal | None


class SKUSalesSummaryOut(BaseModel):
    sku_id: uuid.UUID
    sku_code: str
    sku_name: str
    category: str
    net_quantity: int
    net_sales_amount: Decimal


class SalesTargetUpsert(StrictRequestModel):
    target_amount: Decimal = Field(ge=0)


class SalesTargetOut(BaseModel):
    id: uuid.UUID
    store_id: uuid.UUID
    target_date: date
    target_amount: Decimal


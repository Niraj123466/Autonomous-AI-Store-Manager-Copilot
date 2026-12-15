"""SalesRecord ORM model."""

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class SalesRecord(Base):
    """Historical POS sales entry tied to Store and same-store SKU."""

    __tablename__ = "sales_records"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="ck_sales_records_quantity_positive"),
        CheckConstraint("total_amount >= 0", name="ck_sales_records_total_non_negative"),
        UniqueConstraint("store_id", "external_ref", name="uq_sales_records_store_external_ref"),
        # Prevents a sales record in Store B from referencing an SKU in Store A
        ForeignKeyConstraint(
            ["store_id", "sku_id"],
            ["skus.store_id", "skus.id"],
            ondelete="RESTRICT",
            name="fk_sales_records_store_sku",
        ),
        Index("ix_sales_records_store_date", "store_id", "sale_date"),
        Index("ix_sales_records_sku_id", "sku_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    store_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("stores.id", ondelete="RESTRICT"),
        nullable=False,
    )
    sku_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    sale_date: Mapped[date] = mapped_column(Date, nullable=False)
    external_ref: Mapped[str] = mapped_column(String(64), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    total_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


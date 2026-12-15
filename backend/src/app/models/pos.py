"""POS ORM models: POSTransaction, POSTransactionItem, SalesTarget."""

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
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class POSTransaction(Base):
    """Point-of-sale checkout or return transaction scoped to a Store."""

    __tablename__ = "pos_transactions"
    __table_args__ = (
        CheckConstraint(
            "transaction_type IN ('sale', 'return')",
            name="ck_pos_transactions_type",
        ),
        CheckConstraint("total_amount >= 0", name="ck_pos_transactions_total_non_negative"),
        UniqueConstraint("store_id", "transaction_ref", name="uq_pos_transactions_store_ref"),
        UniqueConstraint("store_id", "id", name="uq_pos_transactions_store_id"),
        Index("ix_pos_transactions_store_occurred", "store_id", "occurred_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    store_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("stores.id", ondelete="RESTRICT"),
        nullable=False,
    )
    transaction_ref: Mapped[str] = mapped_column(String(64), nullable=False)
    transaction_type: Mapped[str] = mapped_column(String(16), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    total_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    items: Mapped[list["POSTransactionItem"]] = relationship(
        back_populates="transaction",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class POSTransactionItem(Base):
    """Line item belonging to a POSTransaction and same-store SKU."""

    __tablename__ = "pos_transaction_items"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="ck_pos_items_quantity_positive"),
        CheckConstraint("unit_price >= 0", name="ck_pos_items_unit_price_non_negative"),
        CheckConstraint("line_total >= 0", name="ck_pos_items_line_total_non_negative"),
        ForeignKeyConstraint(
            ["store_id", "transaction_id"],
            ["pos_transactions.store_id", "pos_transactions.id"],
            ondelete="CASCADE",
            name="fk_pos_items_store_transaction",
        ),
        ForeignKeyConstraint(
            ["store_id", "sku_id"],
            ["skus.store_id", "skus.id"],
            ondelete="RESTRICT",
            name="fk_pos_items_store_sku",
        ),
        Index("ix_pos_items_transaction_id", "transaction_id"),
        Index("ix_pos_items_store_sku", "store_id", "sku_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    transaction_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    store_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    sku_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    line_total: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)

    transaction: Mapped[POSTransaction] = relationship(back_populates="items")


class SalesTarget(Base):
    """Daily sales target per Store."""

    __tablename__ = "sales_targets"
    __table_args__ = (
        CheckConstraint("target_amount >= 0", name="ck_sales_targets_amount_non_negative"),
        UniqueConstraint("store_id", "target_date", name="uq_sales_targets_store_date"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    store_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("stores.id", ondelete="RESTRICT"),
        nullable=False,
    )
    target_date: Mapped[date] = mapped_column(Date, nullable=False)
    target_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


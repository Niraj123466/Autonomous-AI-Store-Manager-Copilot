"""WMS ORM models: InventoryBalance, StockMovement."""

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class InventoryBalance(Base):
    """Warehouse-level inventory balance per Store, Warehouse, and SKU."""

    __tablename__ = "inventory_balances"
    __table_args__ = (
        CheckConstraint("backroom_quantity >= 0", name="ck_inv_bal_backroom_non_negative"),
        CheckConstraint("shelf_quantity >= 0", name="ck_inv_bal_shelf_non_negative"),
        CheckConstraint("reserved_quantity >= 0", name="ck_inv_bal_reserved_non_negative"),
        CheckConstraint(
            "reserved_quantity <= backroom_quantity + shelf_quantity",
            name="ck_inv_bal_reserved_lte_on_hand",
        ),
        UniqueConstraint("store_id", "warehouse_id", "sku_id", name="uq_inv_bal_store_wh_sku"),
        ForeignKeyConstraint(
            ["store_id", "warehouse_id"],
            ["warehouses.store_id", "warehouses.id"],
            ondelete="RESTRICT",
            name="fk_inv_bal_store_warehouse",
        ),
        ForeignKeyConstraint(
            ["store_id", "sku_id"],
            ["skus.store_id", "skus.id"],
            ondelete="RESTRICT",
            name="fk_inv_bal_store_sku",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    store_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("stores.id", ondelete="RESTRICT"),
        nullable=False,
    )
    warehouse_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    sku_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    backroom_quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    shelf_quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    reserved_quantity: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    @property
    def on_hand_quantity(self) -> int:
        return self.backroom_quantity + self.shelf_quantity

    @property
    def available_quantity(self) -> int:
        return self.on_hand_quantity - self.reserved_quantity


class StockMovement(Base):
    """Immutable ledger of warehouse stock movements."""

    __tablename__ = "stock_movements"
    __table_args__ = (
        CheckConstraint(
            "movement_type IN ('replenishment', 'transfer', 'receipt', "
            "'adjustment', 'sale', 'return')",
            name="ck_stock_movements_type",
        ),
        CheckConstraint("quantity_delta != 0", name="ck_stock_movements_delta_non_zero"),
        ForeignKeyConstraint(
            ["store_id", "sku_id"],
            ["skus.store_id", "skus.id"],
            ondelete="RESTRICT",
            name="fk_stock_movements_store_sku",
        ),
        Index("ix_stock_movements_store_sku_occurred", "store_id", "sku_id", "occurred_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    store_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("stores.id", ondelete="RESTRICT"),
        nullable=False,
    )
    sku_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    from_warehouse_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    to_warehouse_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    movement_type: Mapped[str] = mapped_column(String(32), nullable=False)
    quantity_delta: Mapped[int] = mapped_column(Integer, nullable=False)
    reference_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class TransferRequest(Base):
    """Pending inter-warehouse transfer request for AUT-13 (H-type approval required)."""

    __tablename__ = "transfer_requests"
    __table_args__ = (
        CheckConstraint("requested_quantity > 0", name="ck_transfer_req_qty_positive"),
        CheckConstraint(
            "status IN ('pending', 'approved', 'rejected', 'executed', 'cancelled')",
            name="ck_transfer_req_status",
        ),
        CheckConstraint(
            "from_warehouse_id <> to_warehouse_id",
            name="ck_transfer_req_distinct_warehouses",
        ),
        UniqueConstraint("store_id", "transfer_ref", name="uq_transfer_req_store_ref"),
        ForeignKeyConstraint(
            ["store_id", "from_warehouse_id"],
            ["warehouses.store_id", "warehouses.id"],
            ondelete="RESTRICT",
            name="fk_transfer_req_from_wh",
        ),
        ForeignKeyConstraint(
            ["store_id", "to_warehouse_id"],
            ["warehouses.store_id", "warehouses.id"],
            ondelete="RESTRICT",
            name="fk_transfer_req_to_wh",
        ),
        ForeignKeyConstraint(
            ["store_id", "sku_id"],
            ["skus.store_id", "skus.id"],
            ondelete="RESTRICT",
            name="fk_transfer_req_store_sku",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    store_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("stores.id", ondelete="RESTRICT"),
        nullable=False,
    )
    transfer_ref: Mapped[str] = mapped_column(String(64), nullable=False)
    from_warehouse_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    to_warehouse_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    sku_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    requested_quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    requested_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="pending", server_default="pending"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

"""ERP ORM models: Supplier, PurchaseRequisition, PurchaseOrder."""

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Supplier(Base):
    """Vendor supplying SKUs to a Store."""

    __tablename__ = "suppliers"
    __table_args__ = (
        CheckConstraint("lead_time_days >= 0", name="ck_suppliers_lead_time_non_negative"),
        UniqueConstraint("store_id", "supplier_code", name="uq_suppliers_store_code"),
        UniqueConstraint("store_id", "id", name="uq_suppliers_store_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    store_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("stores.id", ondelete="RESTRICT"),
        nullable=False,
    )
    supplier_code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    contact_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    lead_time_days: Mapped[int] = mapped_column(Integer, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class PurchaseRequisition(Base):
    """Purchase requisition for restocking a Store SKU from a Supplier."""

    __tablename__ = "purchase_requisitions"
    __table_args__ = (
        CheckConstraint("requested_quantity > 0", name="ck_purchase_req_qty_positive"),
        CheckConstraint(
            "status IN ('pending', 'approved', 'rejected', 'converted', 'cancelled')",
            name="ck_purchase_req_status",
        ),
        UniqueConstraint("store_id", "requisition_ref", name="uq_purchase_req_store_ref"),
        ForeignKeyConstraint(
            ["store_id", "sku_id"],
            ["skus.store_id", "skus.id"],
            ondelete="RESTRICT",
            name="fk_purchase_req_store_sku",
        ),
        ForeignKeyConstraint(
            ["store_id", "supplier_id"],
            ["suppliers.store_id", "suppliers.id"],
            ondelete="RESTRICT",
            name="fk_purchase_req_store_supplier",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    store_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("stores.id", ondelete="RESTRICT"),
        nullable=False,
    )
    requisition_ref: Mapped[str] = mapped_column(String(64), nullable=False)
    sku_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    supplier_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    requested_quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class PurchaseOrder(Base):
    """Purchase order placed with a Supplier for a Store SKU."""

    __tablename__ = "purchase_orders"
    __table_args__ = (
        CheckConstraint("ordered_quantity > 0", name="ck_purchase_orders_qty_positive"),
        CheckConstraint("unit_cost >= 0", name="ck_purchase_orders_unit_cost_non_negative"),
        CheckConstraint(
            "status IN ('ordered', 'in_transit', 'received', 'overdue', 'cancelled')",
            name="ck_purchase_orders_status",
        ),
        UniqueConstraint("store_id", "po_number", name="uq_purchase_orders_store_po_number"),
        ForeignKeyConstraint(
            ["store_id", "sku_id"],
            ["skus.store_id", "skus.id"],
            ondelete="RESTRICT",
            name="fk_purchase_orders_store_sku",
        ),
        ForeignKeyConstraint(
            ["store_id", "supplier_id"],
            ["suppliers.store_id", "suppliers.id"],
            ondelete="RESTRICT",
            name="fk_purchase_orders_store_supplier",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    store_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("stores.id", ondelete="RESTRICT"),
        nullable=False,
    )
    po_number: Mapped[str] = mapped_column(String(64), nullable=False)
    requisition_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("purchase_requisitions.id", ondelete="SET NULL"),
        nullable=True,
    )
    supplier_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    sku_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    ordered_quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_cost: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    ordered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expected_delivery_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


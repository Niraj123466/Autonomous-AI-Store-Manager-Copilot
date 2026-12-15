"""SKU ORM model."""

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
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


class SKU(Base):
    """Stock-keeping unit scoped to a Store."""

    __tablename__ = "skus"
    __table_args__ = (
        CheckConstraint("unit_price >= 0", name="ck_skus_unit_price_non_negative"),
        CheckConstraint("reorder_level >= 0", name="ck_skus_reorder_level_non_negative"),
        UniqueConstraint("store_id", "sku_code", name="uq_skus_store_sku_code"),
        # Composite unique target for sales_records same-store FK integrity
        UniqueConstraint("store_id", "id", name="uq_skus_store_id"),
        Index("ix_skus_store_id", "store_id"),
        Index("ix_skus_category", "category"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    store_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("stores.id", ondelete="RESTRICT"),
        nullable=False,
    )
    sku_code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    category: Mapped[str] = mapped_column(String(128), nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    reorder_level: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


"""HR ORM models: EmployeeShift, EmployeeAvailability, ShiftCoverageRequirement."""

import uuid
from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class EmployeeShift(Base):
    """Scheduled shift for a Store Employee."""

    __tablename__ = "employee_shifts"
    __table_args__ = (
        CheckConstraint("end_time > start_time", name="ck_employee_shifts_time_range"),
        CheckConstraint(
            "status IN ('scheduled', 'completed', 'absent', 'cancelled')",
            name="ck_employee_shifts_status",
        ),
        ForeignKeyConstraint(
            ["store_id", "employee_id"],
            ["employees.store_id", "employees.id"],
            ondelete="RESTRICT",
            name="fk_employee_shifts_store_employee",
        ),
        Index("ix_employee_shifts_store_date", "store_id", "shift_date"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    store_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("stores.id", ondelete="RESTRICT"),
        nullable=False,
    )
    employee_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    shift_date: Mapped[date] = mapped_column(Date, nullable=False)
    start_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    role_required: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class EmployeeAvailability(Base):
    """Availability window for a Store Employee."""

    __tablename__ = "employee_availability"
    __table_args__ = (
        CheckConstraint("end_time > start_time", name="ck_employee_avail_time_range"),
        ForeignKeyConstraint(
            ["store_id", "employee_id"],
            ["employees.store_id", "employees.id"],
            ondelete="RESTRICT",
            name="fk_employee_avail_store_employee",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    store_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("stores.id", ondelete="RESTRICT"),
        nullable=False,
    )
    employee_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    available_date: Mapped[date] = mapped_column(Date, nullable=False)
    start_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    is_available: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")


class ShiftCoverageRequirement(Base):
    """Required staffing headcount per shift window and role."""

    __tablename__ = "shift_coverage_requirements"
    __table_args__ = (
        CheckConstraint("window_end > window_start", name="ck_shift_cov_time_range"),
        CheckConstraint("required_count > 0", name="ck_shift_cov_required_positive"),
        UniqueConstraint(
            "store_id",
            "window_start",
            "window_end",
            "role_required",
            name="uq_shift_cov_store_window_role",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    store_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("stores.id", ondelete="RESTRICT"),
        nullable=False,
    )
    shift_date: Mapped[date] = mapped_column(Date, nullable=False)
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    window_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    role_required: Mapped[str] = mapped_column(String(128), nullable=False)
    required_count: Mapped[int] = mapped_column(Integer, nullable=False)


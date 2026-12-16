"""Task & Service Desk ORM models: OperationalTask, CustomerComplaint, ServiceTicket."""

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


class OperationalTask(Base):
    """Store operational task with due date, priority, and escalation state."""

    __tablename__ = "operational_tasks"
    __table_args__ = (
        CheckConstraint(
            "priority IN ('low', 'medium', 'high', 'critical')",
            name="ck_operational_tasks_priority",
        ),
        CheckConstraint(
            "status IN ('open', 'in_progress', 'completed', 'cancelled')",
            name="ck_operational_tasks_status",
        ),
        CheckConstraint("escalation_level >= 0", name="ck_operational_tasks_escalation_non_neg"),
        UniqueConstraint("store_id", "task_ref", name="uq_operational_tasks_store_ref"),
        ForeignKeyConstraint(
            ["store_id", "assigned_employee_id"],
            ["employees.store_id", "employees.id"],
            ondelete="RESTRICT",
            name="fk_operational_tasks_store_employee",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    store_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("stores.id", ondelete="RESTRICT"),
        nullable=False,
    )
    task_ref: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    assigned_employee_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    priority: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    escalation_level: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    escalated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class CustomerComplaint(Base):
    """Customer-reported issue scoped to a Store."""

    __tablename__ = "customer_complaints"
    __table_args__ = (
        CheckConstraint(
            "severity IN ('low', 'medium', 'high', 'critical')",
            name="ck_customer_complaints_severity",
        ),
        UniqueConstraint("store_id", "complaint_ref", name="uq_customer_complaints_store_ref"),
        UniqueConstraint("store_id", "id", name="uq_customer_complaints_store_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    store_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("stores.id", ondelete="RESTRICT"),
        nullable=False,
    )
    complaint_ref: Mapped[str] = mapped_column(String(64), nullable=False)
    customer_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    reported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class ServiceTicket(Base):
    """Service desk ticket optionally linked to a CustomerComplaint."""

    __tablename__ = "service_tickets"
    __table_args__ = (
        CheckConstraint(
            "priority IN ('low', 'medium', 'high', 'critical')",
            name="ck_service_tickets_priority",
        ),
        CheckConstraint(
            "status IN ('open', 'in_progress', 'escalated', 'resolved', 'closed')",
            name="ck_service_tickets_status",
        ),
        UniqueConstraint("store_id", "ticket_ref", name="uq_service_tickets_store_ref"),
        ForeignKeyConstraint(
            ["store_id", "complaint_id"],
            ["customer_complaints.store_id", "customer_complaints.id"],
            ondelete="SET NULL",
            name="fk_service_tickets_store_complaint",
        ),
        ForeignKeyConstraint(
            ["store_id", "assigned_employee_id"],
            ["employees.store_id", "employees.id"],
            ondelete="RESTRICT",
            name="fk_service_tickets_store_employee",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    store_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("stores.id", ondelete="RESTRICT"),
        nullable=False,
    )
    ticket_ref: Mapped[str] = mapped_column(String(64), nullable=False)
    complaint_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    priority: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    assigned_queue: Mapped[str] = mapped_column(String(64), nullable=False)
    assigned_employee_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    sla_due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class SimulatedNotification(Base):
    """Persistent simulated reminder/escalation notification for AUT-30."""

    __tablename__ = "simulated_notifications"
    __table_args__ = (
        CheckConstraint(
            "recipient_type IN ('employee', 'manager')",
            name="ck_sim_notifications_recipient_type",
        ),
        CheckConstraint(
            "notification_type IN ('reminder', 'escalation')",
            name="ck_sim_notifications_type",
        ),
        CheckConstraint(
            "escalation_level >= 0",
            name="ck_sim_notifications_esc_level_non_neg",
        ),
        CheckConstraint(
            "(recipient_type = 'employee' AND recipient_employee_id IS NOT NULL "
            "AND recipient_user_id IS NULL) OR "
            "(recipient_type = 'manager' AND recipient_user_id IS NOT NULL "
            "AND recipient_employee_id IS NULL)",
            name="ck_sim_notifications_single_recipient",
        ),
        UniqueConstraint(
            "organization_id",
            "store_id",
            "idempotency_key",
            name="uq_sim_notifications_tenant_idem",
        ),
        ForeignKeyConstraint(
            ["organization_id", "store_id"],
            ["stores.organization_id", "stores.id"],
            ondelete="RESTRICT",
            name="fk_sim_notifications_org_store",
        ),
        ForeignKeyConstraint(
            ["store_id", "task_id"],
            ["operational_tasks.store_id", "operational_tasks.id"],
            ondelete="RESTRICT",
            name="fk_sim_notifications_store_task",
        ),
        ForeignKeyConstraint(
            ["store_id", "recipient_employee_id"],
            ["employees.store_id", "employees.id"],
            ondelete="RESTRICT",
            name="fk_sim_notifications_store_employee",
        ),
        ForeignKeyConstraint(
            ["organization_id", "recipient_user_id"],
            ["users.organization_id", "users.id"],
            ondelete="RESTRICT",
            name="fk_sim_notifications_org_user",
        ),
        Index(
            "ix_sim_notifications_store_task_sent",
            "store_id",
            "task_id",
            "sent_at_sim_time",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    store_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    task_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    recipient_type: Mapped[str] = mapped_column(String(16), nullable=False)
    recipient_employee_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    recipient_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    notification_type: Mapped[str] = mapped_column(String(24), nullable=False)
    escalation_level: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    sent_at_sim_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


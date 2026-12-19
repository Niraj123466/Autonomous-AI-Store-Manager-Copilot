"""Simulated Task & Service Desk Adapter backed by PostgreSQL."""

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.exceptions import (
    DomainInvariantError,
    DomainNotFoundError,
    DomainValidationError,
    InvalidStateTransitionError,
)
from app.models.employee import Employee
from app.models.store import Store
from app.models.task_desk import (
    CustomerComplaint,
    OperationalTask,
    ServiceTicket,
    SimulatedNotification,
)
from app.models.user import User
from app.services import audit_service, simulated_clock_service

_TASK_TRANSITIONS: dict[str, set[str]] = {
    "open": {"in_progress", "completed", "cancelled"},
    "in_progress": {"completed", "cancelled"},
    "completed": set(),
    "cancelled": set(),
}

_TICKET_TRANSITIONS: dict[str, set[str]] = {
    "open": {"in_progress", "escalated", "resolved", "closed"},
    "in_progress": {"escalated", "resolved", "closed"},
    "escalated": {"in_progress", "resolved", "closed"},
    "resolved": {"closed", "open"},
    "closed": set(),
}


class SimulatedTaskServiceDeskAdapter:
    """PostgreSQL-backed TaskServiceDeskAdapter implementation."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def list_tasks(
        self,
        *,
        store_id: uuid.UUID,
        status: str | None = None,
        priority: str | None = None,
        overdue_only: bool = False,
    ) -> list[dict[str, Any]]:
        stmt = (
            select(OperationalTask)
            .where(OperationalTask.store_id == store_id)
            .order_by(OperationalTask.due_at.asc())
        )
        if status is not None:
            stmt = stmt.where(OperationalTask.status == status)
        if priority is not None:
            stmt = stmt.where(OperationalTask.priority == priority)
        rows = list(self._db.scalars(stmt).all())
        if overdue_only:
            now = simulated_clock_service.get_current_time(self._db, store_id)
            rows = [
                t
                for t in rows
                if t.status in {"open", "in_progress"} and t.due_at < now
            ]
        emp_names = self._employee_names_by_id(
            store_id,
            [t.assigned_employee_id for t in rows if t.assigned_employee_id is not None],
        )
        return [
            self._serialize_task(
                t,
                assigned_employee_name=emp_names.get(t.assigned_employee_id)
                if t.assigned_employee_id is not None
                else None,
            )
            for t in rows
        ]

    def create_task(
        self,
        *,
        store_id: uuid.UUID,
        task_ref: str,
        title: str,
        description: str,
        priority: str,
        due_at: datetime,
        assigned_employee_id: uuid.UUID | None = None,
        actor_user_id: uuid.UUID | None = None,
        actor_role: str | None = None,
    ) -> dict[str, Any]:
        if due_at.tzinfo is None:
            due_at = due_at.replace(tzinfo=UTC)
        if assigned_employee_id is not None:
            self._require_active_employee(store_id, assigned_employee_id)
        existing = self._db.scalar(
            select(OperationalTask).where(
                OperationalTask.store_id == store_id, OperationalTask.task_ref == task_ref
            )
        )
        if existing is not None:
            raise DomainInvariantError(
                f"Duplicate task_ref {task_ref!r}.", code="DUPLICATE_TASK_REF"
            )
        now = simulated_clock_service.get_current_time(self._db, store_id)
        task = OperationalTask(
            store_id=store_id,
            task_ref=task_ref,
            title=title,
            description=description,
            assigned_employee_id=assigned_employee_id,
            priority=priority,
            status="open",
            due_at=due_at,
            escalation_level=0,
            escalated_at=None,
            created_at=now,
            updated_at=now,
        )
        self._db.add(task)
        self._db.flush()
        self._audit(
            store_id=store_id,
            event_type="desk.task_created",
            target_type="operational_task",
            target_id=str(task.id),
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            details={"task_ref": task_ref, "priority": priority},
        )
        return self._serialize_task(task)

    def update_task(
        self,
        *,
        store_id: uuid.UUID,
        task_id: uuid.UUID,
        status: str | None = None,
        priority: str | None = None,
        assigned_employee_id: uuid.UUID | None = None,
        escalate: bool = False,
        actor_user_id: uuid.UUID | None = None,
        actor_role: str | None = None,
    ) -> dict[str, Any]:
        task = self._db.scalar(
            select(OperationalTask).where(
                OperationalTask.store_id == store_id, OperationalTask.id == task_id
            )
        )
        if task is None:
            raise DomainNotFoundError(f"Operational task {task_id} not found in store.")
        if status is not None and status != task.status:
            if status not in _TASK_TRANSITIONS.get(task.status, set()):
                raise InvalidStateTransitionError(
                    f"Cannot transition task from {task.status!r} to {status!r}."
                )
            task.status = status
        if priority is not None:
            task.priority = priority
        if assigned_employee_id is not None:
            self._require_active_employee(store_id, assigned_employee_id)
            task.assigned_employee_id = assigned_employee_id
        now = simulated_clock_service.get_current_time(self._db, store_id)
        if escalate:
            task.escalation_level += 1
            task.escalated_at = now
        task.updated_at = now
        self._db.flush()
        self._audit(
            store_id=store_id,
            event_type="desk.task_updated",
            target_type="operational_task",
            target_id=str(task.id),
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            details={"status": task.status, "escalation_level": task.escalation_level},
        )
        return self._serialize_task(task)

    def list_complaints(self, *, store_id: uuid.UUID) -> list[dict[str, Any]]:
        rows = list(
            self._db.scalars(
                select(CustomerComplaint)
                .where(CustomerComplaint.store_id == store_id)
                .order_by(CustomerComplaint.reported_at.desc())
            ).all()
        )
        return [self._serialize_complaint(c) for c in rows]

    def record_complaint(
        self,
        *,
        store_id: uuid.UUID,
        complaint_ref: str,
        category: str,
        description: str,
        severity: str,
        customer_name: str | None = None,
        reported_at: datetime | None = None,
        actor_user_id: uuid.UUID | None = None,
        actor_role: str | None = None,
    ) -> dict[str, Any]:
        existing = self._db.scalar(
            select(CustomerComplaint).where(
                CustomerComplaint.store_id == store_id,
                CustomerComplaint.complaint_ref == complaint_ref,
            )
        )
        if existing is not None:
            raise DomainInvariantError(
                f"Duplicate complaint_ref {complaint_ref!r}.",
                code="DUPLICATE_COMPLAINT_REF",
            )
        effective_time = reported_at or simulated_clock_service.get_current_time(self._db, store_id)
        if effective_time.tzinfo is None:
            effective_time = effective_time.replace(tzinfo=UTC)
        complaint = CustomerComplaint(
            store_id=store_id,
            complaint_ref=complaint_ref,
            customer_name=customer_name,
            category=category,
            description=description,
            severity=severity,
            reported_at=effective_time,
        )
        self._db.add(complaint)
        self._db.flush()
        self._audit(
            store_id=store_id,
            event_type="desk.complaint_recorded",
            target_type="customer_complaint",
            target_id=str(complaint.id),
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            details={"complaint_ref": complaint_ref, "severity": severity},
        )
        return self._serialize_complaint(complaint)

    def list_tickets(
        self,
        *,
        store_id: uuid.UUID,
        status: str | None = None,
        priority: str | None = None,
    ) -> list[dict[str, Any]]:
        stmt = (
            select(ServiceTicket)
            .where(ServiceTicket.store_id == store_id)
            .order_by(ServiceTicket.sla_due_at.asc())
        )
        if status is not None:
            stmt = stmt.where(ServiceTicket.status == status)
        if priority is not None:
            stmt = stmt.where(ServiceTicket.priority == priority)
        rows = list(self._db.scalars(stmt).all())
        emp_names = self._employee_names_by_id(
            store_id,
            [t.assigned_employee_id for t in rows if t.assigned_employee_id is not None],
        )
        return [
            self._serialize_ticket(
                t,
                assigned_employee_name=emp_names.get(t.assigned_employee_id)
                if t.assigned_employee_id is not None
                else None,
            )
            for t in rows
        ]

    def create_ticket(
        self,
        *,
        store_id: uuid.UUID,
        ticket_ref: str,
        title: str,
        priority: str,
        assigned_queue: str,
        sla_due_at: datetime,
        complaint_id: uuid.UUID | None = None,
        assigned_employee_id: uuid.UUID | None = None,
        actor_user_id: uuid.UUID | None = None,
        actor_role: str | None = None,
    ) -> dict[str, Any]:
        if priority not in {"low", "medium", "high", "critical"}:
            raise DomainValidationError(
                f"Invalid ticket priority {priority!r}; expected low, medium, high, or critical."
            )
        if sla_due_at.tzinfo is None:
            sla_due_at = sla_due_at.replace(tzinfo=UTC)
        if complaint_id is not None:
            comp = self._db.scalar(
                select(CustomerComplaint).where(
                    CustomerComplaint.store_id == store_id, CustomerComplaint.id == complaint_id
                )
            )
            if comp is None:
                raise DomainNotFoundError(f"Complaint {complaint_id} not found in store.")
        if assigned_employee_id is not None:
            self._require_active_employee(store_id, assigned_employee_id)
        existing = self._db.scalar(
            select(ServiceTicket).where(
                ServiceTicket.store_id == store_id, ServiceTicket.ticket_ref == ticket_ref
            )
        )
        if existing is not None:
            raise DomainInvariantError(
                f"Duplicate ticket_ref {ticket_ref!r}.", code="DUPLICATE_TICKET_REF"
            )
        now = simulated_clock_service.get_current_time(self._db, store_id)
        ticket = ServiceTicket(
            store_id=store_id,
            ticket_ref=ticket_ref,
            complaint_id=complaint_id,
            title=title,
            priority=priority,
            status="open",
            assigned_queue=assigned_queue,
            assigned_employee_id=assigned_employee_id,
            sla_due_at=sla_due_at,
            created_at=now,
            updated_at=now,
        )
        self._db.add(ticket)
        self._db.flush()
        self._audit(
            store_id=store_id,
            event_type="desk.ticket_created",
            target_type="service_ticket",
            target_id=str(ticket.id),
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            details={"ticket_ref": ticket_ref, "priority": priority},
        )
        return self._serialize_ticket(ticket)

    def update_ticket(
        self,
        *,
        store_id: uuid.UUID,
        ticket_id: uuid.UUID,
        status: str | None = None,
        priority: str | None = None,
        assigned_queue: str | None = None,
        assigned_employee_id: uuid.UUID | None = None,
        actor_user_id: uuid.UUID | None = None,
        actor_role: str | None = None,
    ) -> dict[str, Any]:
        ticket = self._db.scalar(
            select(ServiceTicket).where(
                ServiceTicket.store_id == store_id, ServiceTicket.id == ticket_id
            )
        )
        if ticket is None:
            raise DomainNotFoundError(f"Service ticket {ticket_id} not found in store.")
        if status is not None and status != ticket.status:
            if status not in _TICKET_TRANSITIONS.get(ticket.status, set()):
                raise InvalidStateTransitionError(
                    f"Cannot transition ticket from {ticket.status!r} to {status!r}."
                )
            ticket.status = status
        if priority is not None:
            ticket.priority = priority
        if assigned_queue is not None:
            ticket.assigned_queue = assigned_queue
        if assigned_employee_id is not None:
            self._require_active_employee(store_id, assigned_employee_id)
            ticket.assigned_employee_id = assigned_employee_id
        ticket.updated_at = simulated_clock_service.get_current_time(self._db, store_id)
        self._db.flush()
        self._audit(
            store_id=store_id,
            event_type="desk.ticket_updated",
            target_type="service_ticket",
            target_id=str(ticket.id),
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            details={"status": ticket.status, "priority": ticket.priority},
        )
        return self._serialize_ticket(ticket)

    def send_notification(
        self,
        *,
        store_id: uuid.UUID,
        task_id: uuid.UUID,
        recipient_type: str,
        recipient_employee_id: uuid.UUID | None = None,
        recipient_user_id: uuid.UUID | None = None,
        notification_type: str,
        escalation_level: int,
        idempotency_key: str,
        message: str,
        sent_at_sim_time: datetime | None = None,
        actor_user_id: uuid.UUID | None = None,
        actor_role: str | None = None,
    ) -> dict[str, Any]:
        if recipient_type not in {"employee", "manager"}:
            raise DomainValidationError(
                f"Invalid recipient_type {recipient_type!r}; expected 'employee' or 'manager'."
            )
        if notification_type not in {"reminder", "escalation"}:
            raise DomainValidationError(
                f"Invalid notification_type {notification_type!r}; "
                "expected 'reminder' or 'escalation'."
            )
        if escalation_level < 0:
            raise DomainValidationError("escalation_level must be >= 0.")

        store = self._db.scalar(select(Store).where(Store.id == store_id))
        if store is None:
            raise DomainNotFoundError(f"Store {store_id} not found.")

        task = self._db.scalar(
            select(OperationalTask).where(
                OperationalTask.store_id == store_id, OperationalTask.id == task_id
            )
        )
        if task is None:
            raise DomainNotFoundError(f"Operational task {task_id} not found in store.")

        if recipient_type == "employee":
            if recipient_employee_id is None or recipient_user_id is not None:
                raise DomainValidationError(
                    "Employee notifications require recipient_employee_id and no recipient_user_id."
                )
            self._require_active_employee(store_id, recipient_employee_id)
        else:
            if recipient_user_id is None or recipient_employee_id is not None:
                raise DomainValidationError(
                    "Manager notifications require recipient_user_id and no recipient_employee_id."
                )
            user = self._db.scalar(
                select(User).where(
                    User.id == recipient_user_id,
                    User.organization_id == store.organization_id,
                    User.is_active.is_(True),
                )
            )
            if user is None:
                raise DomainNotFoundError(
                    f"Active user {recipient_user_id} not found in organization."
                )
            if user.role == "Manager" and user.store_id != store_id:
                raise DomainInvariantError(
                    "Manager recipient is not assigned to this store.",
                    code="CROSS_STORE_RECIPIENT",
                )

        existing = self._db.scalar(
            select(SimulatedNotification).where(
                SimulatedNotification.organization_id == store.organization_id,
                SimulatedNotification.store_id == store_id,
                SimulatedNotification.idempotency_key == idempotency_key,
            )
        )
        if existing is not None:
            out = self._serialize_notification(existing)
            out["deduplicated"] = True
            return out

        sim_ts = sent_at_sim_time or simulated_clock_service.get_current_time(self._db, store_id)
        if sim_ts.tzinfo is None:
            sim_ts = sim_ts.replace(tzinfo=UTC)

        notif = SimulatedNotification(
            organization_id=store.organization_id,
            store_id=store_id,
            task_id=task_id,
            recipient_type=recipient_type,
            recipient_employee_id=recipient_employee_id,
            recipient_user_id=recipient_user_id,
            notification_type=notification_type,
            escalation_level=escalation_level,
            idempotency_key=idempotency_key,
            message=message,
            sent_at_sim_time=sim_ts,
        )
        self._db.add(notif)
        self._db.flush()
        self._audit(
            store_id=store_id,
            event_type="desk.notification_sent",
            target_type="simulated_notification",
            target_id=str(notif.id),
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            details={
                "task_id": str(task_id),
                "notification_type": notification_type,
                "recipient_type": recipient_type,
                "escalation_level": escalation_level,
            },
        )
        out = self._serialize_notification(notif)
        out["deduplicated"] = False
        return out

    def list_notifications(
        self,
        *,
        store_id: uuid.UUID,
        task_id: uuid.UUID | None = None,
        notification_type: str | None = None,
        recipient_type: str | None = None,
    ) -> list[dict[str, Any]]:
        stmt = (
            select(SimulatedNotification)
            .where(SimulatedNotification.store_id == store_id)
            .order_by(SimulatedNotification.sent_at_sim_time.desc())
        )
        if task_id is not None:
            stmt = stmt.where(SimulatedNotification.task_id == task_id)
        if notification_type is not None:
            stmt = stmt.where(SimulatedNotification.notification_type == notification_type)
        if recipient_type is not None:
            stmt = stmt.where(SimulatedNotification.recipient_type == recipient_type)
        rows = list(self._db.scalars(stmt).all())
        return [self._serialize_notification(n) for n in rows]

    def _require_active_employee(self, store_id: uuid.UUID, employee_id: uuid.UUID) -> None:
        emp = self._db.scalar(
            select(Employee).where(Employee.store_id == store_id, Employee.id == employee_id)
        )
        if emp is None:
            raise DomainNotFoundError(f"Employee {employee_id} not found in store.")
        if not emp.is_active:
            raise DomainInvariantError(
                "Cannot assign inactive employee.", code="INACTIVE_EMPLOYEE"
            )

    def _audit(
        self,
        *,
        store_id: uuid.UUID,
        event_type: str,
        target_type: str,
        target_id: str,
        actor_user_id: uuid.UUID | None,
        actor_role: str | None,
        details: dict[str, Any],
    ) -> None:
        store = self._db.scalar(select(Store).where(Store.id == store_id))
        audit_service.record_event(
            self._db,
            event_type=event_type,
            outcome="success",
            visibility_scope="store_policy_permitted",
            organization_id=store.organization_id if store else None,
            store_id=store_id,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            target_type=target_type,
            target_id=target_id,
            details=details,
        )

    def _employee_names_by_id(
        self, store_id: uuid.UUID, employee_ids: list[uuid.UUID]
    ) -> dict[uuid.UUID, str]:
        if not employee_ids:
            return {}
        unique_ids = list(dict.fromkeys(employee_ids))
        rows = self._db.execute(
            select(Employee.id, Employee.full_name).where(
                Employee.store_id == store_id,
                Employee.id.in_(unique_ids),
            )
        ).all()
        return {row[0]: str(row[1]) for row in rows}

    @staticmethod
    def _serialize_task(
        t: OperationalTask,
        *,
        assigned_employee_name: str | None = None,
    ) -> dict[str, Any]:
        return {
            "id": t.id,
            "store_id": t.store_id,
            "task_ref": t.task_ref,
            "title": t.title,
            "description": t.description,
            "assigned_employee_id": t.assigned_employee_id,
            "assigned_employee_name": assigned_employee_name,
            "priority": t.priority,
            "status": t.status,
            "due_at": t.due_at,
            "escalation_level": t.escalation_level,
            "escalated_at": t.escalated_at,
            "created_at": t.created_at,
            "updated_at": t.updated_at,
        }

    @staticmethod
    def _serialize_complaint(c: CustomerComplaint) -> dict[str, Any]:
        return {
            "id": c.id,
            "store_id": c.store_id,
            "complaint_ref": c.complaint_ref,
            "customer_name": c.customer_name,
            "category": c.category,
            "description": c.description,
            "severity": c.severity,
            "reported_at": c.reported_at,
        }

    @staticmethod
    def _serialize_ticket(
        t: ServiceTicket,
        *,
        assigned_employee_name: str | None = None,
    ) -> dict[str, Any]:
        return {
            "id": t.id,
            "store_id": t.store_id,
            "ticket_ref": t.ticket_ref,
            "complaint_id": t.complaint_id,
            "title": t.title,
            "priority": t.priority,
            "status": t.status,
            "assigned_queue": t.assigned_queue,
            "assigned_employee_id": t.assigned_employee_id,
            "assigned_employee_name": assigned_employee_name,
            "sla_due_at": t.sla_due_at,
            "created_at": t.created_at,
            "updated_at": t.updated_at,
        }

    @staticmethod
    def _serialize_notification(n: SimulatedNotification) -> dict[str, Any]:
        return {
            "id": n.id,
            "organization_id": n.organization_id,
            "store_id": n.store_id,
            "task_id": n.task_id,
            "recipient_type": n.recipient_type,
            "recipient_employee_id": n.recipient_employee_id,
            "recipient_user_id": n.recipient_user_id,
            "notification_type": n.notification_type,
            "escalation_level": n.escalation_level,
            "idempotency_key": n.idempotency_key,
            "message": n.message,
            "sent_at_sim_time": n.sent_at_sim_time,
            "created_at": n.created_at,
        }


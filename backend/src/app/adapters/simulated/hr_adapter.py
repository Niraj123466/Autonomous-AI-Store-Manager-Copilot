"""Simulated HR Adapter backed by PostgreSQL."""

import uuid
from datetime import UTC, date, datetime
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
from app.models.hr import EmployeeAvailability, EmployeeShift, ShiftCoverageRequirement
from app.models.store import Store
from app.services import audit_service

_SHIFT_TRANSITIONS: dict[str, set[str]] = {
    "scheduled": {"completed", "absent", "cancelled"},
    "completed": set(),
    "absent": set(),
    "cancelled": set(),
}


class SimulatedHRAdapter:
    """PostgreSQL-backed HRAdapter implementation."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def list_employees(
        self, *, store_id: uuid.UUID, active_only: bool = True
    ) -> list[dict[str, Any]]:
        """List non-sensitive store employee directory records."""
        stmt = (
            select(Employee)
            .where(Employee.store_id == store_id)
            .order_by(Employee.full_name.asc(), Employee.employee_code.asc())
        )
        if active_only:
            stmt = stmt.where(Employee.is_active.is_(True))
        return [
            {
                "id": emp.id,
                "employee_code": emp.employee_code,
                "full_name": emp.full_name,
                "job_role": emp.job_role,
                "is_active": emp.is_active,
            }
            for emp in self._db.scalars(stmt).all()
        ]

    def list_shifts(
        self, *, store_id: uuid.UUID, shift_date: date | None = None
    ) -> list[dict[str, Any]]:
        stmt = (
            select(EmployeeShift)
            .where(EmployeeShift.store_id == store_id)
            .order_by(EmployeeShift.start_time.asc())
        )
        if shift_date is not None:
            stmt = stmt.where(EmployeeShift.shift_date == shift_date)
        return [self._serialize_shift(s) for s in self._db.scalars(stmt).all()]

    def create_shift(
        self,
        *,
        store_id: uuid.UUID,
        employee_id: uuid.UUID,
        shift_date: date,
        start_time: datetime,
        end_time: datetime,
        role_required: str,
        actor_user_id: uuid.UUID | None = None,
        actor_role: str | None = None,
    ) -> dict[str, Any]:
        if start_time.tzinfo is None:
            start_time = start_time.replace(tzinfo=UTC)
        if end_time.tzinfo is None:
            end_time = end_time.replace(tzinfo=UTC)
        if end_time <= start_time:
            raise DomainValidationError("Shift end_time must be strictly after start_time.")

        emp = self._db.scalar(
            select(Employee).where(Employee.store_id == store_id, Employee.id == employee_id)
        )
        if emp is None:
            raise DomainNotFoundError(f"Employee {employee_id} not found in store.")
        if not emp.is_active:
            raise DomainInvariantError(
                "Cannot assign shift to an inactive employee.", code="INACTIVE_EMPLOYEE"
            )

        overlapping = self._db.scalar(
            select(EmployeeShift).where(
                EmployeeShift.store_id == store_id,
                EmployeeShift.employee_id == employee_id,
                EmployeeShift.status == "scheduled",
                EmployeeShift.start_time < end_time,
                EmployeeShift.end_time > start_time,
            )
        )
        if overlapping is not None:
            raise DomainInvariantError(
                "Employee already has an overlapping scheduled shift.",
                code="OVERLAPPING_SHIFT",
            )

        shift = EmployeeShift(
            store_id=store_id,
            employee_id=employee_id,
            shift_date=shift_date,
            start_time=start_time,
            end_time=end_time,
            role_required=role_required,
            status="scheduled",
        )
        self._db.add(shift)
        self._db.flush()
        self._audit(
            store_id=store_id,
            event_type="hr.shift_scheduled",
            target_id=str(shift.id),
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            details={"employee_id": str(employee_id), "role_required": role_required},
        )
        return self._serialize_shift(shift)

    def update_shift_status(
        self,
        *,
        store_id: uuid.UUID,
        shift_id: uuid.UUID,
        new_status: str,
        actor_user_id: uuid.UUID | None = None,
        actor_role: str | None = None,
    ) -> dict[str, Any]:
        shift = self._db.scalar(
            select(EmployeeShift).where(
                EmployeeShift.store_id == store_id, EmployeeShift.id == shift_id
            )
        )
        if shift is None:
            raise DomainNotFoundError(f"Shift {shift_id} not found in store.")
        allowed = _SHIFT_TRANSITIONS.get(shift.status, set())
        if new_status not in allowed:
            raise InvalidStateTransitionError(
                f"Cannot transition shift from {shift.status!r} to {new_status!r}."
            )
        shift.status = new_status
        self._db.flush()
        self._audit(
            store_id=store_id,
            event_type="hr.shift_status_updated",
            target_id=str(shift.id),
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            details={"new_status": new_status},
        )
        return self._serialize_shift(shift)

    def list_availability(
        self, *, store_id: uuid.UUID, available_date: date | None = None
    ) -> list[dict[str, Any]]:
        stmt = select(EmployeeAvailability).where(EmployeeAvailability.store_id == store_id)
        if available_date is not None:
            stmt = stmt.where(EmployeeAvailability.available_date == available_date)
        rows = list(self._db.scalars(stmt).all())
        return [
            {
                "id": a.id,
                "store_id": a.store_id,
                "employee_id": a.employee_id,
                "available_date": a.available_date,
                "start_time": a.start_time,
                "end_time": a.end_time,
                "is_available": a.is_available,
            }
            for a in rows
        ]

    def get_coverage_report(
        self, *, store_id: uuid.UUID, shift_date: date
    ) -> list[dict[str, Any]]:
        reqs = list(
            self._db.scalars(
                select(ShiftCoverageRequirement)
                .where(
                    ShiftCoverageRequirement.store_id == store_id,
                    ShiftCoverageRequirement.shift_date == shift_date,
                )
                .order_by(
                    ShiftCoverageRequirement.window_start.asc(),
                    ShiftCoverageRequirement.role_required.asc(),
                )
            ).all()
        )
        shifts = list(
            self._db.scalars(
                select(EmployeeShift).where(
                    EmployeeShift.store_id == store_id,
                    EmployeeShift.shift_date == shift_date,
                    EmployeeShift.status == "scheduled",
                )
            ).all()
        )
        report: list[dict[str, Any]] = []
        for req in reqs:
            scheduled_count = sum(
                1
                for s in shifts
                if s.role_required == req.role_required
                and s.start_time < req.window_end
                and s.end_time > req.window_start
            )
            shortfall = max(0, req.required_count - scheduled_count)
            report.append(
                {
                    "shift_date": req.shift_date,
                    "window_start": req.window_start,
                    "window_end": req.window_end,
                    "role_required": req.role_required,
                    "required_count": req.required_count,
                    "scheduled_count": scheduled_count,
                    "shortfall": shortfall,
                }
            )
        return report

    def _audit(
        self,
        *,
        store_id: uuid.UUID,
        event_type: str,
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
            target_type="employee_shift",
            target_id=target_id,
            details=details,
        )

    @staticmethod
    def _serialize_shift(s: EmployeeShift) -> dict[str, Any]:
        return {
            "id": s.id,
            "store_id": s.store_id,
            "employee_id": s.employee_id,
            "shift_date": s.shift_date,
            "start_time": s.start_time,
            "end_time": s.end_time,
            "role_required": s.role_required,
            "status": s.status,
        }


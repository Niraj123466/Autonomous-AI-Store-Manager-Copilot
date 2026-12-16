"""Modular Protocol interfaces for operational systems (INT-01).

Real integrations can implement these same contracts to replace simulated adapters.
"""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Protocol


class POSAdapter(Protocol):
    """Point of Sale system interface."""

    def list_transactions(
        self,
        *,
        store_id: uuid.UUID,
        start_date: date | None = None,
        end_date: date | None = None,
        transaction_type: str | None = None,
    ) -> list[dict[str, Any]]: ...

    def record_transaction(
        self,
        *,
        store_id: uuid.UUID,
        transaction_ref: str,
        transaction_type: str,
        items: list[dict[str, Any]],
        occurred_at: datetime | None = None,
        notes: str | None = None,
        actor_user_id: uuid.UUID | None = None,
        actor_role: str | None = None,
    ) -> dict[str, Any]: ...

    def get_daily_summary(
        self, *, store_id: uuid.UUID, start_date: date, end_date: date
    ) -> list[dict[str, Any]]: ...

    def get_sku_sales(
        self, *, store_id: uuid.UUID, start_date: date, end_date: date
    ) -> list[dict[str, Any]]: ...

    def upsert_sales_target(
        self,
        *,
        store_id: uuid.UUID,
        target_date: date,
        target_amount: Decimal,
        actor_user_id: uuid.UUID | None = None,
        actor_role: str | None = None,
    ) -> dict[str, Any]: ...


class ERPAdapter(Protocol):
    """Enterprise Resource Planning (suppliers & purchasing) interface."""

    def list_suppliers(self, *, store_id: uuid.UUID) -> list[dict[str, Any]]: ...

    def list_requisitions(
        self, *, store_id: uuid.UUID, status: str | None = None
    ) -> list[dict[str, Any]]: ...

    def create_requisition(
        self,
        *,
        store_id: uuid.UUID,
        requisition_ref: str,
        sku_id: uuid.UUID,
        supplier_id: uuid.UUID,
        requested_quantity: int,
        reason: str,
        actor_user_id: uuid.UUID | None = None,
        actor_role: str | None = None,
    ) -> dict[str, Any]: ...

    def update_requisition_status(
        self,
        *,
        store_id: uuid.UUID,
        requisition_id: uuid.UUID,
        new_status: str,
        actor_user_id: uuid.UUID | None = None,
        actor_role: str | None = None,
    ) -> dict[str, Any]: ...

    def list_purchase_orders(
        self,
        *,
        store_id: uuid.UUID,
        status: str | None = None,
        overdue_only: bool = False,
    ) -> list[dict[str, Any]]: ...

    def create_purchase_order(
        self,
        *,
        store_id: uuid.UUID,
        po_number: str,
        supplier_id: uuid.UUID,
        sku_id: uuid.UUID,
        ordered_quantity: int,
        unit_cost: Decimal,
        expected_delivery_at: datetime,
        requisition_id: uuid.UUID | None = None,
        actor_user_id: uuid.UUID | None = None,
        actor_role: str | None = None,
    ) -> dict[str, Any]: ...

    def update_purchase_order_status(
        self,
        *,
        store_id: uuid.UUID,
        po_id: uuid.UUID,
        new_status: str,
        target_warehouse_id: uuid.UUID | None = None,
        actor_user_id: uuid.UUID | None = None,
        actor_role: str | None = None,
    ) -> dict[str, Any]: ...


class WMSAdapter(Protocol):
    """Warehouse Management System interface."""

    def list_inventory(
        self,
        *,
        store_id: uuid.UUID,
        warehouse_id: uuid.UUID | None = None,
        sku_id: uuid.UUID | None = None,
    ) -> list[dict[str, Any]]: ...

    def list_movements(
        self,
        *,
        store_id: uuid.UUID,
        sku_id: uuid.UUID | None = None,
        movement_type: str | None = None,
    ) -> list[dict[str, Any]]: ...

    def replenish_shelf(
        self,
        *,
        store_id: uuid.UUID,
        warehouse_id: uuid.UUID,
        sku_id: uuid.UUID,
        quantity: int,
        reason: str,
        reference_id: str | None = None,
        actor_user_id: uuid.UUID | None = None,
        actor_role: str | None = None,
    ) -> dict[str, Any]: ...

    def transfer_stock(
        self,
        *,
        store_id: uuid.UUID,
        from_warehouse_id: uuid.UUID,
        to_warehouse_id: uuid.UUID,
        sku_id: uuid.UUID,
        quantity: int,
        reason: str,
        reference_id: str | None = None,
        actor_user_id: uuid.UUID | None = None,
        actor_role: str | None = None,
    ) -> dict[str, Any]: ...

    def adjust_inventory(
        self,
        *,
        store_id: uuid.UUID,
        warehouse_id: uuid.UUID,
        sku_id: uuid.UUID,
        quantity_delta: int,
        location: str,
        reason: str,
        reference_id: str | None = None,
        actor_user_id: uuid.UUID | None = None,
        actor_role: str | None = None,
    ) -> dict[str, Any]: ...

    def receive_stock(
        self,
        *,
        store_id: uuid.UUID,
        warehouse_id: uuid.UUID,
        sku_id: uuid.UUID,
        quantity: int,
        reason: str,
        reference_id: str | None = None,
        actor_user_id: uuid.UUID | None = None,
        actor_role: str | None = None,
    ) -> dict[str, Any]: ...

    def create_transfer_request(
        self,
        *,
        store_id: uuid.UUID,
        transfer_ref: str,
        from_warehouse_id: uuid.UUID,
        to_warehouse_id: uuid.UUID,
        sku_id: uuid.UUID,
        requested_quantity: int,
        reason: str,
        requested_by_user_id: uuid.UUID | None = None,
        actor_role: str | None = None,
    ) -> dict[str, Any]: ...

    def get_transfer_request(
        self,
        *,
        store_id: uuid.UUID,
        transfer_request_id: uuid.UUID | None = None,
        transfer_ref: str | None = None,
    ) -> dict[str, Any] | None: ...

    def list_transfer_requests(
        self,
        *,
        store_id: uuid.UUID,
        status: str | None = None,
    ) -> list[dict[str, Any]]: ...

    def update_transfer_request_status(
        self,
        *,
        store_id: uuid.UUID,
        transfer_request_id: uuid.UUID,
        new_status: str,
        actor_user_id: uuid.UUID | None = None,
        actor_role: str | None = None,
    ) -> dict[str, Any]: ...


class HRAdapter(Protocol):
    """Human Resources & Rostering interface."""

    def list_shifts(
        self, *, store_id: uuid.UUID, shift_date: date | None = None
    ) -> list[dict[str, Any]]: ...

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
    ) -> dict[str, Any]: ...

    def update_shift_status(
        self,
        *,
        store_id: uuid.UUID,
        shift_id: uuid.UUID,
        new_status: str,
        actor_user_id: uuid.UUID | None = None,
        actor_role: str | None = None,
    ) -> dict[str, Any]: ...

    def list_availability(
        self, *, store_id: uuid.UUID, available_date: date | None = None
    ) -> list[dict[str, Any]]: ...

    def get_coverage_report(
        self, *, store_id: uuid.UUID, shift_date: date
    ) -> list[dict[str, Any]]: ...


class TaskServiceDeskAdapter(Protocol):
    """Operational Task & Customer Service Desk interface."""

    def list_tasks(
        self,
        *,
        store_id: uuid.UUID,
        status: str | None = None,
        priority: str | None = None,
        overdue_only: bool = False,
    ) -> list[dict[str, Any]]: ...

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
    ) -> dict[str, Any]: ...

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
    ) -> dict[str, Any]: ...

    def list_complaints(self, *, store_id: uuid.UUID) -> list[dict[str, Any]]: ...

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
    ) -> dict[str, Any]: ...

    def list_tickets(
        self,
        *,
        store_id: uuid.UUID,
        status: str | None = None,
        priority: str | None = None,
    ) -> list[dict[str, Any]]: ...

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
    ) -> dict[str, Any]: ...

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
    ) -> dict[str, Any]: ...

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
    ) -> dict[str, Any]: ...

    def list_notifications(
        self,
        *,
        store_id: uuid.UUID,
        task_id: uuid.UUID | None = None,
        notification_type: str | None = None,
        recipient_type: str | None = None,
    ) -> list[dict[str, Any]]: ...


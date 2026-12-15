"""Simulated ERP Adapter backed by PostgreSQL."""

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.exceptions import (
    DomainInvariantError,
    DomainNotFoundError,
    DomainValidationError,
    InvalidStateTransitionError,
)
from app.adapters.simulated.wms_adapter import SimulatedWMSAdapter
from app.models.erp import PurchaseOrder, PurchaseRequisition, Supplier
from app.models.sku import SKU
from app.models.store import Store
from app.models.warehouse import Warehouse
from app.services import audit_service, simulated_clock_service

_REQ_TRANSITIONS: dict[str, set[str]] = {
    "pending": {"approved", "rejected", "cancelled"},
    "approved": {"converted", "cancelled"},
    "rejected": set(),
    "converted": set(),
    "cancelled": set(),
}

_PO_TRANSITIONS: dict[str, set[str]] = {
    "ordered": {"in_transit", "received", "overdue", "cancelled"},
    "in_transit": {"received", "overdue", "cancelled"},
    "overdue": {"received", "cancelled"},
    "received": set(),
    "cancelled": set(),
}


class SimulatedERPAdapter:
    """PostgreSQL-backed ERPAdapter implementation."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def list_suppliers(self, *, store_id: uuid.UUID) -> list[dict[str, Any]]:
        rows = list(
            self._db.scalars(
                select(Supplier)
                .where(Supplier.store_id == store_id)
                .order_by(Supplier.supplier_code)
            ).all()
        )
        return [
            {
                "id": s.id,
                "store_id": s.store_id,
                "supplier_code": s.supplier_code,
                "name": s.name,
                "contact_email": s.contact_email,
                "lead_time_days": s.lead_time_days,
                "is_active": s.is_active,
            }
            for s in rows
        ]

    def list_requisitions(
        self, *, store_id: uuid.UUID, status: str | None = None
    ) -> list[dict[str, Any]]:
        stmt = (
            select(PurchaseRequisition)
            .where(PurchaseRequisition.store_id == store_id)
            .order_by(PurchaseRequisition.requested_at.desc())
        )
        if status is not None:
            stmt = stmt.where(PurchaseRequisition.status == status)
        return [self._serialize_req(r) for r in self._db.scalars(stmt).all()]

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
    ) -> dict[str, Any]:
        if requested_quantity <= 0:
            raise DomainValidationError("requested_quantity must be greater than 0.")
        self._require_sku_and_supplier(store_id, sku_id, supplier_id)
        existing = self._db.scalar(
            select(PurchaseRequisition).where(
                PurchaseRequisition.store_id == store_id,
                PurchaseRequisition.requisition_ref == requisition_ref,
            )
        )
        if existing is not None:
            raise DomainInvariantError(
                f"Duplicate requisition_ref {requisition_ref!r}.",
                code="DUPLICATE_REQUISITION_REF",
            )
        now = simulated_clock_service.get_current_time(self._db, store_id)
        req = PurchaseRequisition(
            store_id=store_id,
            requisition_ref=requisition_ref,
            sku_id=sku_id,
            supplier_id=supplier_id,
            requested_quantity=requested_quantity,
            reason=reason,
            status="pending",
            requested_at=now,
            updated_at=now,
        )
        self._db.add(req)
        self._db.flush()
        self._audit(
            store_id=store_id,
            event_type="erp.requisition_created",
            target_type="purchase_requisition",
            target_id=str(req.id),
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            details={"requisition_ref": requisition_ref, "requested_quantity": requested_quantity},
        )
        return self._serialize_req(req)

    def update_requisition_status(
        self,
        *,
        store_id: uuid.UUID,
        requisition_id: uuid.UUID,
        new_status: str,
        actor_user_id: uuid.UUID | None = None,
        actor_role: str | None = None,
    ) -> dict[str, Any]:
        req = self._db.scalar(
            select(PurchaseRequisition).where(
                PurchaseRequisition.store_id == store_id,
                PurchaseRequisition.id == requisition_id,
            )
        )
        if req is None:
            raise DomainNotFoundError(f"Purchase requisition {requisition_id} not found.")
        allowed = _REQ_TRANSITIONS.get(req.status, set())
        if new_status not in allowed:
            raise InvalidStateTransitionError(
                f"Cannot transition requisition from {req.status!r} to {new_status!r}."
            )
        now = simulated_clock_service.get_current_time(self._db, store_id)
        req.status = new_status
        req.updated_at = now
        self._db.flush()
        self._audit(
            store_id=store_id,
            event_type="erp.requisition_status_updated",
            target_type="purchase_requisition",
            target_id=str(req.id),
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            details={"new_status": new_status},
        )
        return self._serialize_req(req)

    def list_purchase_orders(
        self,
        *,
        store_id: uuid.UUID,
        status: str | None = None,
        overdue_only: bool = False,
    ) -> list[dict[str, Any]]:
        stmt = (
            select(PurchaseOrder)
            .where(PurchaseOrder.store_id == store_id)
            .order_by(PurchaseOrder.expected_delivery_at.asc())
        )
        if status is not None:
            stmt = stmt.where(PurchaseOrder.status == status)
        rows = list(self._db.scalars(stmt).all())
        if overdue_only:
            now = simulated_clock_service.get_current_time(self._db, store_id)
            rows = [
                po
                for po in rows
                if po.status in {"ordered", "in_transit", "overdue"}
                and (po.status == "overdue" or po.expected_delivery_at < now)
            ]
        return [self._serialize_po(po) for po in rows]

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
    ) -> dict[str, Any]:
        if ordered_quantity <= 0:
            raise DomainValidationError("ordered_quantity must be greater than 0.")
        if unit_cost < Decimal("0.00"):
            raise DomainValidationError("unit_cost cannot be negative.")
        self._require_sku_and_supplier(store_id, sku_id, supplier_id)
        if expected_delivery_at.tzinfo is None:
            expected_delivery_at = expected_delivery_at.replace(tzinfo=UTC)

        existing = self._db.scalar(
            select(PurchaseOrder).where(
                PurchaseOrder.store_id == store_id, PurchaseOrder.po_number == po_number
            )
        )
        if existing is not None:
            raise DomainInvariantError(
                f"Duplicate po_number {po_number!r}.", code="DUPLICATE_PO_NUMBER"
            )

        now = simulated_clock_service.get_current_time(self._db, store_id)
        if requisition_id is not None:
            req = self._db.scalar(
                select(PurchaseRequisition).where(
                    PurchaseRequisition.store_id == store_id,
                    PurchaseRequisition.id == requisition_id,
                )
            )
            if req is None:
                raise DomainNotFoundError(f"Purchase requisition {requisition_id} not found.")
            if req.status != "approved":
                raise InvalidStateTransitionError(
                    "Only approved requisitions can be converted to purchase orders."
                )
            req.status = "converted"
            req.updated_at = now

        po = PurchaseOrder(
            store_id=store_id,
            po_number=po_number,
            requisition_id=requisition_id,
            supplier_id=supplier_id,
            sku_id=sku_id,
            ordered_quantity=ordered_quantity,
            unit_cost=unit_cost,
            status="ordered",
            ordered_at=now,
            expected_delivery_at=expected_delivery_at,
            received_at=None,
            updated_at=now,
        )
        self._db.add(po)
        self._db.flush()
        self._audit(
            store_id=store_id,
            event_type="erp.purchase_order_created",
            target_type="purchase_order",
            target_id=str(po.id),
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            details={"po_number": po_number, "ordered_quantity": ordered_quantity},
        )
        return self._serialize_po(po)

    def update_purchase_order_status(
        self,
        *,
        store_id: uuid.UUID,
        po_id: uuid.UUID,
        new_status: str,
        target_warehouse_id: uuid.UUID | None = None,
        actor_user_id: uuid.UUID | None = None,
        actor_role: str | None = None,
    ) -> dict[str, Any]:
        po = self._db.scalar(
            select(PurchaseOrder).where(
                PurchaseOrder.store_id == store_id, PurchaseOrder.id == po_id
            )
        )
        if po is None:
            raise DomainNotFoundError(f"Purchase order {po_id} not found.")
        allowed = _PO_TRANSITIONS.get(po.status, set())
        if new_status not in allowed:
            raise InvalidStateTransitionError(
                f"Cannot transition purchase order from {po.status!r} to {new_status!r}."
            )

        now = simulated_clock_service.get_current_time(self._db, store_id)
        po.status = new_status
        po.updated_at = now
        if new_status == "received":
            po.received_at = now
            wh_id = target_warehouse_id
            if wh_id is None:
                default_wh = self._db.scalar(
                    select(Warehouse)
                    .where(Warehouse.store_id == store_id)
                    .order_by(Warehouse.code.asc())
                )
                if default_wh is None:
                    raise DomainNotFoundError("No warehouse found for store to receive PO.")
                wh_id = default_wh.id
            wms = SimulatedWMSAdapter(self._db)
            wms.receive_stock(
                store_id=store_id,
                warehouse_id=wh_id,
                sku_id=po.sku_id,
                quantity=po.ordered_quantity,
                reason=f"Receipt of PO {po.po_number}",
                reference_id=po.po_number,
                actor_user_id=actor_user_id,
                actor_role=actor_role,
            )

        self._db.flush()
        self._audit(
            store_id=store_id,
            event_type="erp.purchase_order_status_updated",
            target_type="purchase_order",
            target_id=str(po.id),
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            details={"po_number": po.po_number, "new_status": new_status},
        )
        return self._serialize_po(po)

    def _require_sku_and_supplier(
        self, store_id: uuid.UUID, sku_id: uuid.UUID, supplier_id: uuid.UUID
    ) -> None:
        sku = self._db.scalar(select(SKU).where(SKU.store_id == store_id, SKU.id == sku_id))
        if sku is None:
            raise DomainNotFoundError(f"SKU {sku_id} not found in store.")
        supplier = self._db.scalar(
            select(Supplier).where(Supplier.store_id == store_id, Supplier.id == supplier_id)
        )
        if supplier is None:
            raise DomainNotFoundError(f"Supplier {supplier_id} not found in store.")
        if not supplier.is_active:
            raise DomainInvariantError("Supplier is inactive.", code="INACTIVE_SUPPLIER")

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

    @staticmethod
    def _serialize_req(r: PurchaseRequisition) -> dict[str, Any]:
        return {
            "id": r.id,
            "store_id": r.store_id,
            "requisition_ref": r.requisition_ref,
            "sku_id": r.sku_id,
            "supplier_id": r.supplier_id,
            "requested_quantity": r.requested_quantity,
            "reason": r.reason,
            "status": r.status,
            "requested_at": r.requested_at,
            "updated_at": r.updated_at,
        }

    @staticmethod
    def _serialize_po(po: PurchaseOrder) -> dict[str, Any]:
        return {
            "id": po.id,
            "store_id": po.store_id,
            "po_number": po.po_number,
            "requisition_id": po.requisition_id,
            "supplier_id": po.supplier_id,
            "sku_id": po.sku_id,
            "ordered_quantity": po.ordered_quantity,
            "unit_cost": po.unit_cost,
            "status": po.status,
            "ordered_at": po.ordered_at,
            "expected_delivery_at": po.expected_delivery_at,
            "received_at": po.received_at,
            "updated_at": po.updated_at,
        }


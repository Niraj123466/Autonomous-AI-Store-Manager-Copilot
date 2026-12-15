"""Simulated WMS Adapter backed by PostgreSQL."""

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.exceptions import DomainInvariantError, DomainNotFoundError, DomainValidationError
from app.models.sku import SKU
from app.models.store import Store
from app.models.warehouse import Warehouse
from app.models.wms import InventoryBalance, StockMovement, TransferRequest
from app.services import audit_service, simulated_clock_service


class SimulatedWMSAdapter:
    """PostgreSQL-backed WMSAdapter implementation."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def list_inventory(
        self,
        *,
        store_id: uuid.UUID,
        warehouse_id: uuid.UUID | None = None,
        sku_id: uuid.UUID | None = None,
    ) -> list[dict[str, Any]]:
        stmt = select(InventoryBalance).where(InventoryBalance.store_id == store_id)
        if warehouse_id is not None:
            stmt = stmt.where(InventoryBalance.warehouse_id == warehouse_id)
        if sku_id is not None:
            stmt = stmt.where(InventoryBalance.sku_id == sku_id)
        rows = list(self._db.scalars(stmt).all())
        return [self._serialize_balance(r) for r in rows]

    def list_movements(
        self,
        *,
        store_id: uuid.UUID,
        sku_id: uuid.UUID | None = None,
        movement_type: str | None = None,
    ) -> list[dict[str, Any]]:
        stmt = (
            select(StockMovement)
            .where(StockMovement.store_id == store_id)
            .order_by(StockMovement.occurred_at.desc(), StockMovement.created_at.desc())
        )
        if sku_id is not None:
            stmt = stmt.where(StockMovement.sku_id == sku_id)
        if movement_type is not None:
            stmt = stmt.where(StockMovement.movement_type == movement_type)
        rows = list(self._db.scalars(stmt).all())
        return [self._serialize_movement(m) for m in rows]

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
    ) -> dict[str, Any]:
        if quantity <= 0:
            raise DomainValidationError("Replenishment quantity must be greater than 0.")
        self._require_warehouse_and_sku(store_id, warehouse_id, sku_id)
        bal = self._get_or_create_balance(store_id, warehouse_id, sku_id)
        if bal.backroom_quantity < quantity:
            raise DomainInvariantError(
                f"Insufficient backroom stock ({bal.backroom_quantity} < {quantity}).",
                code="INSUFFICIENT_BACKROOM_STOCK",
            )
        now = simulated_clock_service.get_current_time(self._db, store_id)
        bal.backroom_quantity -= quantity
        bal.shelf_quantity += quantity
        bal.updated_at = now
        self._db.add(
            StockMovement(
                store_id=store_id,
                sku_id=sku_id,
                from_warehouse_id=warehouse_id,
                to_warehouse_id=warehouse_id,
                movement_type="replenishment",
                quantity_delta=quantity,
                reference_id=reference_id,
                reason=reason,
                occurred_at=now,
            )
        )
        self._db.flush()
        self._audit(
            store_id=store_id,
            event_type="wms.replenishment_completed",
            target_id=str(bal.id),
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            details={
                "warehouse_id": str(warehouse_id),
                "sku_id": str(sku_id),
                "quantity": quantity,
            },
        )
        return self._serialize_balance(bal)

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
    ) -> dict[str, Any]:
        if quantity <= 0:
            raise DomainValidationError("Transfer quantity must be greater than 0.")
        if from_warehouse_id == to_warehouse_id:
            raise DomainValidationError("Source and destination warehouses must be different.")
        self._require_warehouse_and_sku(store_id, from_warehouse_id, sku_id)
        self._require_warehouse_and_sku(store_id, to_warehouse_id, sku_id)

        src = self._get_or_create_balance(store_id, from_warehouse_id, sku_id)
        dst = self._get_or_create_balance(store_id, to_warehouse_id, sku_id)
        if src.available_quantity < quantity or src.backroom_quantity < quantity:
            raise DomainInvariantError(
                "Insufficient available backroom stock for transfer "
                f"(backroom={src.backroom_quantity}, "
                f"available={src.available_quantity}, requested={quantity}).",
                code="INSUFFICIENT_STOCK_FOR_TRANSFER",
            )

        now = simulated_clock_service.get_current_time(self._db, store_id)
        src.backroom_quantity -= quantity
        src.updated_at = now
        dst.backroom_quantity += quantity
        dst.updated_at = now

        self._db.add(
            StockMovement(
                store_id=store_id,
                sku_id=sku_id,
                from_warehouse_id=from_warehouse_id,
                to_warehouse_id=to_warehouse_id,
                movement_type="transfer",
                quantity_delta=quantity,
                reference_id=reference_id,
                reason=reason,
                occurred_at=now,
            )
        )
        self._db.flush()
        self._audit(
            store_id=store_id,
            event_type="wms.transfer_completed",
            target_id=str(sku_id),
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            details={
                "from_warehouse_id": str(from_warehouse_id),
                "to_warehouse_id": str(to_warehouse_id),
                "quantity": quantity,
            },
        )
        return {
            "from_balance": self._serialize_balance(src),
            "to_balance": self._serialize_balance(dst),
        }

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
    ) -> dict[str, Any]:
        if quantity_delta == 0:
            raise DomainValidationError("quantity_delta must be non-zero.")
        if location not in {"backroom", "shelf"}:
            raise DomainValidationError("location must be 'backroom' or 'shelf'.")
        self._require_warehouse_and_sku(store_id, warehouse_id, sku_id)
        bal = self._get_or_create_balance(store_id, warehouse_id, sku_id)

        if location == "backroom":
            new_val = bal.backroom_quantity + quantity_delta
            if new_val < 0:
                raise DomainInvariantError(
                    "Adjustment would result in negative backroom stock.",
                    code="NEGATIVE_STOCK_PROHIBITED",
                )
            bal.backroom_quantity = new_val
        else:
            new_val = bal.shelf_quantity + quantity_delta
            if new_val < 0:
                raise DomainInvariantError(
                    "Adjustment would result in negative shelf stock.",
                    code="NEGATIVE_STOCK_PROHIBITED",
                )
            bal.shelf_quantity = new_val

        if bal.reserved_quantity > bal.on_hand_quantity:
            raise DomainInvariantError(
                "Adjustment would drop on-hand stock below reserved quantity.",
                code="RESERVED_EXCEEDS_ON_HAND",
            )

        now = simulated_clock_service.get_current_time(self._db, store_id)
        bal.updated_at = now
        self._db.add(
            StockMovement(
                store_id=store_id,
                sku_id=sku_id,
                from_warehouse_id=warehouse_id if quantity_delta < 0 else None,
                to_warehouse_id=warehouse_id if quantity_delta > 0 else None,
                movement_type="adjustment",
                quantity_delta=quantity_delta,
                reference_id=reference_id,
                reason=reason,
                occurred_at=now,
            )
        )
        self._db.flush()
        self._audit(
            store_id=store_id,
            event_type="wms.inventory_adjusted",
            target_id=str(bal.id),
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            details={
                "warehouse_id": str(warehouse_id),
                "sku_id": str(sku_id),
                "location": location,
                "quantity_delta": quantity_delta,
            },
        )
        return self._serialize_balance(bal)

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
    ) -> dict[str, Any]:
        if quantity <= 0:
            raise DomainValidationError("Received quantity must be greater than 0.")
        self._require_warehouse_and_sku(store_id, warehouse_id, sku_id)
        bal = self._get_or_create_balance(store_id, warehouse_id, sku_id)
        now = simulated_clock_service.get_current_time(self._db, store_id)
        bal.backroom_quantity += quantity
        bal.updated_at = now
        self._db.add(
            StockMovement(
                store_id=store_id,
                sku_id=sku_id,
                from_warehouse_id=None,
                to_warehouse_id=warehouse_id,
                movement_type="receipt",
                quantity_delta=quantity,
                reference_id=reference_id,
                reason=reason,
                occurred_at=now,
            )
        )
        self._db.flush()
        self._audit(
            store_id=store_id,
            event_type="wms.stock_received",
            target_id=str(bal.id),
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            details={
                "warehouse_id": str(warehouse_id),
                "sku_id": str(sku_id),
                "quantity": quantity,
            },
        )
        return self._serialize_balance(bal)

    def _require_warehouse_and_sku(
        self, store_id: uuid.UUID, warehouse_id: uuid.UUID, sku_id: uuid.UUID
    ) -> None:
        wh = self._db.scalar(
            select(Warehouse).where(Warehouse.store_id == store_id, Warehouse.id == warehouse_id)
        )
        if wh is None:
            raise DomainNotFoundError(f"Warehouse {warehouse_id} not found in store.")
        sku = self._db.scalar(select(SKU).where(SKU.store_id == store_id, SKU.id == sku_id))
        if sku is None:
            raise DomainNotFoundError(f"SKU {sku_id} not found in store.")

    def _get_or_create_balance(
        self, store_id: uuid.UUID, warehouse_id: uuid.UUID, sku_id: uuid.UUID
    ) -> InventoryBalance:
        bal = self._db.scalar(
            select(InventoryBalance).where(
                InventoryBalance.store_id == store_id,
                InventoryBalance.warehouse_id == warehouse_id,
                InventoryBalance.sku_id == sku_id,
            )
        )
        if bal is not None:
            return bal
        now = simulated_clock_service.get_current_time(self._db, store_id)
        bal = InventoryBalance(
            store_id=store_id,
            warehouse_id=warehouse_id,
            sku_id=sku_id,
            backroom_quantity=0,
            shelf_quantity=0,
            reserved_quantity=0,
            updated_at=now,
        )
        self._db.add(bal)
        self._db.flush()
        return bal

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
            target_type="inventory_balance",
            target_id=target_id,
            details=details,
        )

    @staticmethod
    def _serialize_balance(b: InventoryBalance) -> dict[str, Any]:
        return {
            "id": b.id,
            "store_id": b.store_id,
            "warehouse_id": b.warehouse_id,
            "sku_id": b.sku_id,
            "backroom_quantity": b.backroom_quantity,
            "shelf_quantity": b.shelf_quantity,
            "reserved_quantity": b.reserved_quantity,
            "on_hand_quantity": b.on_hand_quantity,
            "available_quantity": b.available_quantity,
            "updated_at": b.updated_at,
        }

    @staticmethod
    def _serialize_movement(m: StockMovement) -> dict[str, Any]:
        return {
            "id": m.id,
            "store_id": m.store_id,
            "sku_id": m.sku_id,
            "from_warehouse_id": m.from_warehouse_id,
            "to_warehouse_id": m.to_warehouse_id,
            "movement_type": m.movement_type,
            "quantity_delta": m.quantity_delta,
            "reference_id": m.reference_id,
            "reason": m.reason,
            "occurred_at": m.occurred_at,
        }

    @staticmethod
    def _serialize_transfer_request(req: TransferRequest) -> dict[str, Any]:
        return {
            "id": str(req.id),
            "store_id": str(req.store_id),
            "transfer_ref": req.transfer_ref,
            "from_warehouse_id": str(req.from_warehouse_id),
            "to_warehouse_id": str(req.to_warehouse_id),
            "sku_id": str(req.sku_id),
            "requested_quantity": req.requested_quantity,
            "reason": req.reason,
            "requested_by_user_id": (
                str(req.requested_by_user_id) if req.requested_by_user_id else None
            ),
            "status": req.status,
            "created_at": req.created_at.isoformat(),
            "updated_at": req.updated_at.isoformat(),
        }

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
    ) -> dict[str, Any]:
        if requested_quantity <= 0:
            raise DomainValidationError("Transfer request quantity must be greater than 0.")
        if from_warehouse_id == to_warehouse_id:
            raise DomainValidationError("Source and destination warehouses must differ.")
        self._require_warehouse_and_sku(store_id, from_warehouse_id, sku_id)
        self._require_warehouse_and_sku(store_id, to_warehouse_id, sku_id)

        existing = self._db.scalar(
            select(TransferRequest).where(
                TransferRequest.store_id == store_id,
                TransferRequest.transfer_ref == transfer_ref,
            )
        )
        if existing is not None:
            return self._serialize_transfer_request(existing)

        now = simulated_clock_service.get_current_time(self._db, store_id)
        req = TransferRequest(
            store_id=store_id,
            transfer_ref=transfer_ref,
            from_warehouse_id=from_warehouse_id,
            to_warehouse_id=to_warehouse_id,
            sku_id=sku_id,
            requested_quantity=requested_quantity,
            reason=reason,
            requested_by_user_id=requested_by_user_id,
            status="pending",
            created_at=now,
            updated_at=now,
        )
        self._db.add(req)
        self._db.flush()
        self._audit(
            store_id=store_id,
            event_type="wms.transfer_request_created",
            target_id=str(req.id),
            actor_user_id=requested_by_user_id,
            actor_role=actor_role,
            details={
                "transfer_ref": transfer_ref,
                "sku_id": str(sku_id),
                "from_warehouse_id": str(from_warehouse_id),
                "to_warehouse_id": str(to_warehouse_id),
                "requested_quantity": requested_quantity,
            },
        )
        return self._serialize_transfer_request(req)

    def get_transfer_request(
        self,
        *,
        store_id: uuid.UUID,
        transfer_request_id: uuid.UUID | None = None,
        transfer_ref: str | None = None,
    ) -> dict[str, Any] | None:
        if transfer_request_id is None and transfer_ref is None:
            raise DomainValidationError("Provide transfer_request_id or transfer_ref.")
        stmt = select(TransferRequest).where(TransferRequest.store_id == store_id)
        if transfer_request_id is not None:
            stmt = stmt.where(TransferRequest.id == transfer_request_id)
        if transfer_ref is not None:
            stmt = stmt.where(TransferRequest.transfer_ref == transfer_ref)
        req = self._db.scalar(stmt)
        return self._serialize_transfer_request(req) if req is not None else None

    def list_transfer_requests(
        self,
        *,
        store_id: uuid.UUID,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        stmt = (
            select(TransferRequest)
            .where(TransferRequest.store_id == store_id)
            .order_by(TransferRequest.created_at.desc())
        )
        if status is not None:
            stmt = stmt.where(TransferRequest.status == status)
        rows = list(self._db.scalars(stmt).all())
        return [self._serialize_transfer_request(r) for r in rows]

    def update_transfer_request_status(
        self,
        *,
        store_id: uuid.UUID,
        transfer_request_id: uuid.UUID,
        new_status: str,
        actor_user_id: uuid.UUID | None = None,
        actor_role: str | None = None,
    ) -> dict[str, Any]:
        allowed = {"pending", "approved", "rejected", "executed", "cancelled"}
        if new_status not in allowed:
            raise DomainValidationError(f"Invalid transfer request status '{new_status}'.")
        req = self._db.scalar(
            select(TransferRequest).where(
                TransferRequest.id == transfer_request_id,
                TransferRequest.store_id == store_id,
            )
        )
        if req is None:
            raise DomainNotFoundError("Transfer request not found.")
        req.status = new_status
        req.updated_at = simulated_clock_service.get_current_time(self._db, store_id)
        self._db.flush()
        self._audit(
            store_id=store_id,
            event_type="wms.transfer_request_updated",
            target_id=str(req.id),
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            details={"new_status": new_status},
        )
        return self._serialize_transfer_request(req)

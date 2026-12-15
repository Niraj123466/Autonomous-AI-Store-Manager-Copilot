"""Thin ERP API endpoints under /api/v1/sim/stores/{store_id}/erp."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.adapters.simulated.erp_adapter import SimulatedERPAdapter
from app.core.deps import AuthenticatedContext, get_db, require_store_scope
from app.schemas.simulated.erp import (
    PurchaseOrderCreate,
    PurchaseOrderOut,
    PurchaseOrderStatusUpdate,
    PurchaseRequisitionCreate,
    PurchaseRequisitionOut,
    PurchaseRequisitionStatusUpdate,
    SupplierOut,
)

router = APIRouter(prefix="/sim/stores/{store_id}/erp", tags=["sim-erp"])


@router.get("/suppliers", response_model=list[SupplierOut])
def list_suppliers(
    store_id: uuid.UUID,
    _ctx: Annotated[AuthenticatedContext, Depends(require_store_scope)],
    db: Annotated[Session, Depends(get_db)],
) -> list[dict[str, object]]:
    return SimulatedERPAdapter(db).list_suppliers(store_id=store_id)


@router.get("/requisitions", response_model=list[PurchaseRequisitionOut])
def list_requisitions(
    store_id: uuid.UUID,
    _ctx: Annotated[AuthenticatedContext, Depends(require_store_scope)],
    db: Annotated[Session, Depends(get_db)],
    status_filter: Annotated[str | None, Query(alias="status")] = None,
) -> list[dict[str, object]]:
    return SimulatedERPAdapter(db).list_requisitions(store_id=store_id, status=status_filter)


@router.post(
    "/requisitions",
    response_model=PurchaseRequisitionOut,
    status_code=status.HTTP_201_CREATED,
)
def create_requisition(
    store_id: uuid.UUID,
    payload: PurchaseRequisitionCreate,
    ctx: Annotated[AuthenticatedContext, Depends(require_store_scope)],
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, object]:
    res = SimulatedERPAdapter(db).create_requisition(
        store_id=store_id,
        requisition_ref=payload.requisition_ref,
        sku_id=payload.sku_id,
        supplier_id=payload.supplier_id,
        requested_quantity=payload.requested_quantity,
        reason=payload.reason,
        actor_user_id=ctx.user_id,
        actor_role=ctx.role,
    )
    db.commit()
    return res


@router.patch("/requisitions/{requisition_id}/status", response_model=PurchaseRequisitionOut)
def update_requisition_status(
    store_id: uuid.UUID,
    requisition_id: uuid.UUID,
    payload: PurchaseRequisitionStatusUpdate,
    ctx: Annotated[AuthenticatedContext, Depends(require_store_scope)],
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, object]:
    res = SimulatedERPAdapter(db).update_requisition_status(
        store_id=store_id,
        requisition_id=requisition_id,
        new_status=payload.status,
        actor_user_id=ctx.user_id,
        actor_role=ctx.role,
    )
    db.commit()
    return res


@router.get("/purchase-orders", response_model=list[PurchaseOrderOut])
def list_purchase_orders(
    store_id: uuid.UUID,
    _ctx: Annotated[AuthenticatedContext, Depends(require_store_scope)],
    db: Annotated[Session, Depends(get_db)],
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    overdue_only: Annotated[bool, Query()] = False,
) -> list[dict[str, object]]:
    return SimulatedERPAdapter(db).list_purchase_orders(
        store_id=store_id, status=status_filter, overdue_only=overdue_only
    )


@router.post(
    "/purchase-orders",
    response_model=PurchaseOrderOut,
    status_code=status.HTTP_201_CREATED,
)
def create_purchase_order(
    store_id: uuid.UUID,
    payload: PurchaseOrderCreate,
    ctx: Annotated[AuthenticatedContext, Depends(require_store_scope)],
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, object]:
    res = SimulatedERPAdapter(db).create_purchase_order(
        store_id=store_id,
        po_number=payload.po_number,
        supplier_id=payload.supplier_id,
        sku_id=payload.sku_id,
        ordered_quantity=payload.ordered_quantity,
        unit_cost=payload.unit_cost,
        expected_delivery_at=payload.expected_delivery_at,
        requisition_id=payload.requisition_id,
        actor_user_id=ctx.user_id,
        actor_role=ctx.role,
    )
    db.commit()
    return res


@router.patch("/purchase-orders/{po_id}/status", response_model=PurchaseOrderOut)
def update_purchase_order_status(
    store_id: uuid.UUID,
    po_id: uuid.UUID,
    payload: PurchaseOrderStatusUpdate,
    ctx: Annotated[AuthenticatedContext, Depends(require_store_scope)],
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, object]:
    res = SimulatedERPAdapter(db).update_purchase_order_status(
        store_id=store_id,
        po_id=po_id,
        new_status=payload.status,
        target_warehouse_id=payload.target_warehouse_id,
        actor_user_id=ctx.user_id,
        actor_role=ctx.role,
    )
    db.commit()
    return res

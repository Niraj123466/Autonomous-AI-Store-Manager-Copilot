"""Thin WMS API endpoints under /api/v1/sim/stores/{store_id}/wms."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.adapters.simulated.wms_adapter import SimulatedWMSAdapter
from app.core.deps import AuthenticatedContext, get_db, require_store_scope
from app.schemas.simulated.wms import (
    InventoryAdjustmentRequest,
    InventoryBalanceOut,
    ReplenishmentRequest,
    StockMovementOut,
    TransferRequest,
)

router = APIRouter(prefix="/sim/stores/{store_id}/wms", tags=["sim-wms"])


@router.get("/inventory", response_model=list[InventoryBalanceOut])
def list_inventory(
    store_id: uuid.UUID,
    _ctx: Annotated[AuthenticatedContext, Depends(require_store_scope)],
    db: Annotated[Session, Depends(get_db)],
    warehouse_id: Annotated[uuid.UUID | None, Query()] = None,
    sku_id: Annotated[uuid.UUID | None, Query()] = None,
) -> list[dict[str, object]]:
    return SimulatedWMSAdapter(db).list_inventory(
        store_id=store_id, warehouse_id=warehouse_id, sku_id=sku_id
    )


@router.get("/movements", response_model=list[StockMovementOut])
def list_movements(
    store_id: uuid.UUID,
    _ctx: Annotated[AuthenticatedContext, Depends(require_store_scope)],
    db: Annotated[Session, Depends(get_db)],
    sku_id: Annotated[uuid.UUID | None, Query()] = None,
    movement_type: Annotated[str | None, Query()] = None,
) -> list[dict[str, object]]:
    return SimulatedWMSAdapter(db).list_movements(
        store_id=store_id, sku_id=sku_id, movement_type=movement_type
    )


@router.post("/replenishments", response_model=InventoryBalanceOut)
def replenish_shelf(
    store_id: uuid.UUID,
    payload: ReplenishmentRequest,
    ctx: Annotated[AuthenticatedContext, Depends(require_store_scope)],
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, object]:
    res = SimulatedWMSAdapter(db).replenish_shelf(
        store_id=store_id,
        warehouse_id=payload.warehouse_id,
        sku_id=payload.sku_id,
        quantity=payload.quantity,
        reason=payload.reason,
        reference_id=payload.reference_id,
        actor_user_id=ctx.user_id,
        actor_role=ctx.role,
    )
    db.commit()
    return res


@router.post("/transfers")
def transfer_stock(
    store_id: uuid.UUID,
    payload: TransferRequest,
    ctx: Annotated[AuthenticatedContext, Depends(require_store_scope)],
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, object]:
    res = SimulatedWMSAdapter(db).transfer_stock(
        store_id=store_id,
        from_warehouse_id=payload.from_warehouse_id,
        to_warehouse_id=payload.to_warehouse_id,
        sku_id=payload.sku_id,
        quantity=payload.quantity,
        reason=payload.reason,
        reference_id=payload.reference_id,
        actor_user_id=ctx.user_id,
        actor_role=ctx.role,
    )
    db.commit()
    return res


@router.post("/adjustments", response_model=InventoryBalanceOut)
def adjust_inventory(
    store_id: uuid.UUID,
    payload: InventoryAdjustmentRequest,
    ctx: Annotated[AuthenticatedContext, Depends(require_store_scope)],
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, object]:
    res = SimulatedWMSAdapter(db).adjust_inventory(
        store_id=store_id,
        warehouse_id=payload.warehouse_id,
        sku_id=payload.sku_id,
        quantity_delta=payload.quantity_delta,
        location=payload.location,
        reason=payload.reason,
        reference_id=payload.reference_id,
        actor_user_id=ctx.user_id,
        actor_role=ctx.role,
    )
    db.commit()
    return res

"""Store-scoped read-only operational API endpoints."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.deps import AuthenticatedContext, get_current_context, get_db, require_store_access
from app.schemas.store import (
    EmployeeListResponse,
    EmployeeOut,
    SalesListResponse,
    SalesRecordOut,
    SkuListResponse,
    SkuOut,
    StoreDetail,
    StoreListResponse,
    WarehouseListResponse,
    WarehouseOut,
)
from app.services import store_service

router = APIRouter(prefix="/stores", tags=["stores"])


@router.get("", response_model=StoreListResponse)
def list_stores_endpoint(
    ctx: Annotated[AuthenticatedContext, Depends(get_current_context)],
    db: Annotated[Session, Depends(get_db)],
) -> StoreListResponse:
    """List stores scoped strictly to the authenticated principal's organization or assigned store."""
    items = store_service.list_stores(db, ctx=ctx)
    return StoreListResponse(items=[StoreDetail.model_validate(s) for s in items])


@router.get("/{store_id}", response_model=StoreDetail)
def get_store_endpoint(
    store_id: uuid.UUID,
    ctx: Annotated[AuthenticatedContext, Depends(require_store_access)],
    db: Annotated[Session, Depends(get_db)],
) -> StoreDetail:
    store = store_service.get_store(db, ctx=ctx, store_id=store_id)
    return StoreDetail.model_validate(store)


@router.get("/{store_id}/warehouses", response_model=WarehouseListResponse)
def list_warehouses_endpoint(
    store_id: uuid.UUID,
    ctx: Annotated[AuthenticatedContext, Depends(require_store_access)],
    db: Annotated[Session, Depends(get_db)],
) -> WarehouseListResponse:
    items = store_service.list_warehouses(db, ctx=ctx, store_id=store_id)
    return WarehouseListResponse(items=[WarehouseOut.model_validate(w) for w in items])


@router.get("/{store_id}/skus", response_model=SkuListResponse)
def list_skus_endpoint(
    store_id: uuid.UUID,
    ctx: Annotated[AuthenticatedContext, Depends(require_store_access)],
    db: Annotated[Session, Depends(get_db)],
) -> SkuListResponse:
    items = store_service.list_skus(db, ctx=ctx, store_id=store_id)
    return SkuListResponse(items=[SkuOut.model_validate(s) for s in items])


@router.get("/{store_id}/employees", response_model=EmployeeListResponse)
def list_employees_endpoint(
    store_id: uuid.UUID,
    ctx: Annotated[AuthenticatedContext, Depends(require_store_access)],
    db: Annotated[Session, Depends(get_db)],
) -> EmployeeListResponse:
    items = store_service.list_employees(db, ctx=ctx, store_id=store_id)
    return EmployeeListResponse(items=[EmployeeOut.model_validate(e) for e in items])


@router.get("/{store_id}/sales", response_model=SalesListResponse)
def list_sales_endpoint(
    store_id: uuid.UUID,
    ctx: Annotated[AuthenticatedContext, Depends(require_store_access)],
    db: Annotated[Session, Depends(get_db)],
) -> SalesListResponse:
    items, days_covered = store_service.list_sales(db, ctx=ctx, store_id=store_id)
    return SalesListResponse(
        items=[SalesRecordOut.model_validate(r) for r in items],
        days_covered=days_covered,
    )


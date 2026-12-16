"""Store operational read service."""

import uuid

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.core.deps import AuthenticatedContext
from app.models.employee import Employee
from app.models.sales_record import SalesRecord
from app.models.sku import SKU
from app.models.store import Store
from app.models.warehouse import Warehouse
from app.repositories import store_repository


def list_stores(db: Session, *, ctx: AuthenticatedContext) -> list[Store]:
    """Return stores visible to the authenticated principal (org-scoped for Admin, assigned store for Manager)."""
    if ctx.role == "Administrator":
        return store_repository.list_stores_for_organization(
            db, organization_id=ctx.organization_id
        )
    if ctx.store_id is None:
        return []
    return store_repository.list_stores_for_manager(
        db, organization_id=ctx.organization_id, store_id=ctx.store_id
    )


def get_store(db: Session, *, ctx: AuthenticatedContext, store_id: uuid.UUID) -> Store:
    store = store_repository.get_store_by_id(
        db, store_id=store_id, organization_id=ctx.organization_id
    )
    if store is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "STORE_NOT_FOUND", "message": "Store not found."},
        )
    return store


def list_warehouses(
    db: Session, *, ctx: AuthenticatedContext, store_id: uuid.UUID
) -> list[Warehouse]:
    get_store(db, ctx=ctx, store_id=store_id)
    return store_repository.list_warehouses(db, store_id=store_id)


def list_skus(db: Session, *, ctx: AuthenticatedContext, store_id: uuid.UUID) -> list[SKU]:
    get_store(db, ctx=ctx, store_id=store_id)
    return store_repository.list_skus(db, store_id=store_id)


def list_employees(
    db: Session, *, ctx: AuthenticatedContext, store_id: uuid.UUID
) -> list[Employee]:
    get_store(db, ctx=ctx, store_id=store_id)
    return store_repository.list_employees(db, store_id=store_id)


def list_sales(
    db: Session, *, ctx: AuthenticatedContext, store_id: uuid.UUID
) -> tuple[list[SalesRecord], int]:
    get_store(db, ctx=ctx, store_id=store_id)
    records = store_repository.list_sales_records(db, store_id=store_id)
    days_covered = len({r.sale_date for r in records})
    return records, days_covered


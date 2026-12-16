"""Database repository for store-scoped read-only operational queries."""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.employee import Employee
from app.models.sales_record import SalesRecord
from app.models.sku import SKU
from app.models.store import Store
from app.models.warehouse import Warehouse


def list_stores_for_organization(
    db: Session, *, organization_id: uuid.UUID
) -> list[Store]:
    return list(
        db.scalars(
            select(Store)
            .where(Store.organization_id == organization_id)
            .order_by(Store.code, Store.id)
        ).all()
    )


def list_stores_for_manager(
    db: Session, *, organization_id: uuid.UUID, store_id: uuid.UUID
) -> list[Store]:
    return list(
        db.scalars(
            select(Store)
            .where(Store.organization_id == organization_id, Store.id == store_id)
            .order_by(Store.code, Store.id)
        ).all()
    )


def get_store_by_id(
    db: Session, *, store_id: uuid.UUID, organization_id: uuid.UUID
) -> Store | None:
    return db.scalar(
        select(Store).where(Store.id == store_id, Store.organization_id == organization_id)
    )


def list_warehouses(db: Session, *, store_id: uuid.UUID) -> list[Warehouse]:
    return list(
        db.scalars(
            select(Warehouse).where(Warehouse.store_id == store_id).order_by(Warehouse.code)
        ).all()
    )


def list_skus(db: Session, *, store_id: uuid.UUID) -> list[SKU]:
    return list(
        db.scalars(select(SKU).where(SKU.store_id == store_id).order_by(SKU.sku_code)).all()
    )


def list_employees(db: Session, *, store_id: uuid.UUID) -> list[Employee]:
    return list(
        db.scalars(
            select(Employee).where(Employee.store_id == store_id).order_by(Employee.employee_code)
        ).all()
    )


def list_sales_records(db: Session, *, store_id: uuid.UUID) -> list[SalesRecord]:
    return list(
        db.scalars(
            select(SalesRecord)
            .where(SalesRecord.store_id == store_id)
            .order_by(SalesRecord.sale_date, SalesRecord.external_ref)
        ).all()
    )

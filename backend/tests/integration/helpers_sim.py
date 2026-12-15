"""Isolated per-test fixture builders for Feature 002 integration tests."""

import uuid
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.models.employee import Employee
from app.models.erp import Supplier
from app.models.organization import Organization
from app.models.sku import SKU
from app.models.store import Store
from app.models.user import User
from app.models.warehouse import Warehouse


def create_isolated_store_context(
    db: Session,
    *,
    suffix: str,
    create_admin: bool = True,
) -> dict[str, object]:
    """Create an isolated Org, Store, 2 Warehouses, 2 SKUs, 2 Employees, Supplier, and users."""
    org = Organization(code=f"org-{suffix}", name=f"Org {suffix}")
    db.add(org)
    db.flush()

    store = Store(
        organization_id=org.id,
        code=f"STR-{suffix}",
        name=f"Store {suffix}",
        timezone="UTC",
        is_active=True,
    )
    db.add(store)
    db.flush()

    wh1 = Warehouse(
        store_id=store.id,
        code=f"WH1-{suffix}",
        name="Backroom",
        warehouse_type="backroom",
    )
    wh2 = Warehouse(
        store_id=store.id,
        code=f"WH2-{suffix}",
        name="Secondary",
        warehouse_type="secondary",
    )
    db.add_all([wh1, wh2])
    db.flush()

    sku1 = SKU(
        store_id=store.id,
        sku_code=f"SKU1-{suffix}",
        name="Whole Milk 1L",
        category="Dairy",
        unit_price=Decimal("3.50"),
        reorder_level=10,
    )
    sku2 = SKU(
        store_id=store.id,
        sku_code=f"SKU2-{suffix}",
        name="Sourdough Bread",
        category="Bakery",
        unit_price=Decimal("5.00"),
        reorder_level=8,
    )
    db.add_all([sku1, sku2])
    db.flush()

    emp1 = Employee(
        store_id=store.id,
        employee_code=f"EMP1-{suffix}",
        full_name="Alice Cashier",
        job_role="Cashier",
        is_active=True,
    )
    emp2 = Employee(
        store_id=store.id,
        employee_code=f"EMP2-{suffix}",
        full_name="Bob Inactive",
        job_role="Stocker",
        is_active=False,
    )
    db.add_all([emp1, emp2])
    db.flush()

    supplier = Supplier(
        store_id=store.id,
        supplier_code=f"SUP-{suffix}",
        name="Test Supplier",
        contact_email="sup@example.com",
        lead_time_days=2,
        is_active=True,
    )
    db.add(supplier)
    db.flush()

    password = "TestPassword!123"
    manager = User(
        organization_id=org.id,
        store_id=store.id,
        email=f"mgr-{suffix}@example.com",
        full_name="Store Manager",
        password_hash=hash_password(password),
        role="Manager",
        is_active=True,
    )
    db.add(manager)

    admin: User | None = None
    if create_admin:
        admin = User(
            organization_id=org.id,
            store_id=None,
            email=f"adm-{suffix}@example.com",
            full_name="Org Admin",
            password_hash=hash_password(password),
            role="Administrator",
            is_active=True,
        )
        db.add(admin)

    db.commit()
    return {
        "org": org,
        "store": store,
        "wh1": wh1,
        "wh2": wh2,
        "sku1": sku1,
        "sku2": sku2,
        "emp1": emp1,
        "emp2": emp2,
        "supplier": supplier,
        "manager": manager,
        "admin": admin,
        "password": password,
    }


def login_headers(client: TestClient, email: str, password: str) -> dict[str, str]:
    resp = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def unique_suffix() -> str:
    return uuid.uuid4().hex[:8]


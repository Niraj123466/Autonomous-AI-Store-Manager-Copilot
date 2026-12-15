"""Integration tests for deterministic demo seed, idempotency, env guard, and store reads."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.employee import Employee
from app.models.erp import PurchaseOrder, PurchaseRequisition, Supplier
from app.models.sales_record import SalesRecord
from app.models.simulation import SimulatedClock, SimulatedEvent
from app.models.sku import SKU
from app.models.store import Store
from app.models.task_desk import CustomerComplaint, OperationalTask, ServiceTicket
from app.models.warehouse import Warehouse
from app.models.wms import InventoryBalance
from app.services.seed_service import SeedEnvironmentError, seed_demo_data


def test_seed_demo_blocked_in_production(db_session: Session) -> None:
    prod_settings = Settings(app_env="production", demo_manager_password="DemoPassword!123")
    with pytest.raises(SeedEnvironmentError):
        seed_demo_data(db_session, settings=prod_settings)


def test_seed_demo_exact_counts_idempotency_and_manager_reads(
    client: TestClient, db_session: Session
) -> None:
    demo_settings = Settings(app_env="test", demo_manager_password="DemoPassword!123")
    store = seed_demo_data(db_session, settings=demo_settings)

    # Re-run seed to verify idempotency
    seed_demo_data(db_session, settings=demo_settings)

    assert db_session.scalar(select(func.count(Store.id))) == 1
    assert db_session.scalar(select(func.count(Warehouse.id))) == 2
    assert db_session.scalar(select(func.count(SKU.id))) == 20
    assert db_session.scalar(select(func.count(Employee.id))) == 7
    assert db_session.scalar(select(func.count(SalesRecord.id))) == 14

    # Feature 002 operational seed assertions (idempotent across re-runs)
    assert db_session.scalar(select(func.count(SimulatedClock.id))) == 1
    assert db_session.scalar(select(func.count(Supplier.id))) == 2
    assert db_session.scalar(select(func.count(InventoryBalance.id))) == 40
    assert db_session.scalar(select(func.count(PurchaseRequisition.id))) == 1
    assert db_session.scalar(select(func.count(PurchaseOrder.id))) == 1
    assert db_session.scalar(select(func.count(OperationalTask.id))) == 1
    assert db_session.scalar(select(func.count(CustomerComplaint.id))) == 1
    assert db_session.scalar(select(func.count(ServiceTicket.id))) == 1
    assert db_session.scalar(select(func.count(SimulatedEvent.id))) == 2

    # Unauthenticated request rejected
    assert client.get(f"/api/v1/stores/{store.id}/skus").status_code == 401

    # Authenticate as seeded Demo Manager
    tokens = client.post(
        "/api/v1/auth/login",
        json={"email": "manager@demo.example.com", "password": "DemoPassword!123"},
    ).json()
    headers = {"Authorization": f"Bearer {tokens['access_token']}"}

    assert client.get(f"/api/v1/stores/{store.id}", headers=headers).status_code == 200
    assert (
        len(client.get(f"/api/v1/stores/{store.id}/warehouses", headers=headers).json()["items"])
        == 2
    )
    assert len(client.get(f"/api/v1/stores/{store.id}/skus", headers=headers).json()["items"]) == 20
    assert (
        len(client.get(f"/api/v1/stores/{store.id}/employees", headers=headers).json()["items"])
        == 7
    )
    sales_body = client.get(f"/api/v1/stores/{store.id}/sales", headers=headers).json()
    assert len(sales_body["items"]) == 14
    assert sales_body["days_covered"] == 14


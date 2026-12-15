"""Deterministic, environment-restricted demo seeding service (PLAT-04)."""

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.security import hash_password
from app.models.employee import Employee
from app.models.erp import PurchaseOrder, PurchaseRequisition, Supplier
from app.models.hr import EmployeeAvailability, EmployeeShift, ShiftCoverageRequirement
from app.models.organization import Organization
from app.models.policy_record import PolicyRecord
from app.models.pos import SalesTarget
from app.models.sales_record import SalesRecord
from app.models.simulation import SimulatedClock, SimulatedEvent
from app.models.sku import SKU
from app.models.store import Store
from app.models.task_desk import CustomerComplaint, OperationalTask, ServiceTicket
from app.models.user import User
from app.models.warehouse import Warehouse
from app.models.wms import InventoryBalance
from app.services import audit_service

_ALLOWED_DEMO_ENVS = {"development", "demo", "test"}


class SeedEnvironmentError(RuntimeError):
    """Raised when seed-demo is invoked in a disallowed environment or missing demo config."""


def seed_demo_data(db: Session, *, settings: Settings | None = None) -> Store:
    """Idempotently seed 1 org, 1 store, 2 warehouses, 20 SKUs, 7 employees, 14 days sales.

    Blocked in production; requires DEMO_MANAGER_PASSWORD from environment.
    """
    cfg = settings or get_settings()
    if cfg.app_env not in _ALLOWED_DEMO_ENVS:
        raise SeedEnvironmentError(
            f"seed-demo is prohibited when APP_ENV={cfg.app_env!r}; "
            "allowed environments: development, demo, test."
        )
    if not cfg.demo_manager_password:
        raise SeedEnvironmentError(
            "DEMO_MANAGER_PASSWORD must be configured before running seed-demo."
        )

    try:
        # 1. Organization (demo-org)
        db.execute(
            pg_insert(Organization)
            .values(id=uuid.uuid4(), code="demo-org", name="Demo Supermarket Organization")
            .on_conflict_do_nothing(index_elements=["code"])
        )
        org = db.scalar(select(Organization).where(Organization.code == "demo-org"))
        assert org is not None

        # 2. Store (1)
        db.execute(
            pg_insert(Store)
            .values(
                id=uuid.uuid4(),
                organization_id=org.id,
                code="STORE-001",
                name="FreshMart Flagship Store #001",
                timezone="UTC",
                is_active=True,
            )
            .on_conflict_do_nothing(index_elements=["organization_id", "code"])
        )
        store = db.scalar(
            select(Store).where(Store.organization_id == org.id, Store.code == "STORE-001")
        )
        assert store is not None

        # 3. Warehouses (2)
        warehouses_spec = [
            ("WH-001", "Main Backroom Warehouse", "backroom"),
            ("WH-002", "Secondary Overflow Warehouse", "secondary"),
        ]
        for code, name, w_type in warehouses_spec:
            db.execute(
                pg_insert(Warehouse)
                .values(
                    id=uuid.uuid4(),
                    store_id=store.id,
                    code=code,
                    name=name,
                    warehouse_type=w_type,
                )
                .on_conflict_do_nothing(index_elements=["store_id", "code"])
            )

        # 4. SKUs (20)
        categories = ["Produce", "Dairy", "Bakery", "Beverages", "Pantry"]
        for i in range(1, 21):
            sku_code = f"SKU-{i:03d}"
            db.execute(
                pg_insert(SKU)
                .values(
                    id=uuid.uuid4(),
                    store_id=store.id,
                    sku_code=sku_code,
                    name=f"Demo Product {i:02d}",
                    category=categories[(i - 1) % len(categories)],
                    unit_price=Decimal(f"{2 + i}.99"),
                    reorder_level=10 + (i % 5) * 5,
                )
                .on_conflict_do_nothing(index_elements=["store_id", "sku_code"])
            )

        skus = list(
            db.scalars(select(SKU).where(SKU.store_id == store.id).order_by(SKU.sku_code)).all()
        )

        # 5. Employees (7)
        roles = [
            "Shift Lead",
            "Cashier",
            "Stocker",
            "Inventory Clerk",
            "Produce Associate",
            "Dairy Associate",
            "Customer Service Rep",
        ]
        for i in range(1, 8):
            emp_code = f"EMP-{i:03d}"
            db.execute(
                pg_insert(Employee)
                .values(
                    id=uuid.uuid4(),
                    store_id=store.id,
                    employee_code=emp_code,
                    full_name=f"Demo Employee {i:02d}",
                    job_role=roles[i - 1],
                    is_active=True,
                )
                .on_conflict_do_nothing(index_elements=["store_id", "employee_code"])
            )

        # 6. Sales history (14 days)
        anchor_date = date(2026, 12, 15)
        for day_offset in range(14):
            sale_day = anchor_date - timedelta(days=day_offset)
            sku = skus[day_offset % len(skus)]
            qty = 5 + (day_offset % 4)
            total = sku.unit_price * qty
            db.execute(
                pg_insert(SalesRecord)
                .values(
                    id=uuid.uuid4(),
                    store_id=store.id,
                    sku_id=sku.id,
                    sale_date=sale_day,
                    external_ref=f"DEMO-SALE-D{day_offset + 1:02d}",
                    quantity=qty,
                    total_amount=total,
                )
                .on_conflict_do_nothing(index_elements=["store_id", "external_ref"])
            )

        # 7. Baseline configurable policy records
        db.execute(
            pg_insert(PolicyRecord)
            .values(
                id=uuid.uuid4(),
                organization_id=org.id,
                store_id=store.id,
                policy_key="audit_retention_days",
                policy_value_json={"days": 365},
            )
            .on_conflict_do_nothing(index_elements=["organization_id", "store_id", "policy_key"])
        )

        # 8. Demo Manager account (no hardcoded password in source code)
        db.execute(
            pg_insert(User)
            .values(
                id=uuid.uuid4(),
                organization_id=org.id,
                store_id=store.id,
                email="manager@demo.example.com",
                full_name="Demo Store Manager",
                password_hash=hash_password(cfg.demo_manager_password),
                role="Manager",
                is_active=True,
            )
            .on_conflict_do_nothing(index_elements=["email"])
        )

        # 9. Feature 002: Simulated Systems operational seed (idempotent)
        _seed_simulated_systems(db, store=store, skus=skus, anchor_date=anchor_date)

        audit_service.record_event(
            db,
            event_type="system.seed",
            outcome="success",
            visibility_scope="admin_only",
            organization_id=org.id,
            store_id=store.id,
            target_type="store",
            target_id=store.code,
            details={"warehouses": 2, "skus": 20, "employees": 7, "sales_days": 14},
        )
        db.commit()
        return store
    except Exception:
        db.rollback()
        raise


def _seed_simulated_systems(
    db: Session, *, store: Store, skus: list[SKU], anchor_date: date
) -> None:
    """Idempotently seed Feature 002 simulated operational records for the demo store."""
    sim_now = datetime(2026, 12, 16, 8, 0, 0, tzinfo=UTC)
    sim_date = date(2026, 12, 16)

    # 1. Per-store Simulated Clock
    db.execute(
        pg_insert(SimulatedClock)
        .values(
            id=uuid.uuid4(),
            store_id=store.id,
            current_sim_time=sim_now,
            timezone=store.timezone,
            updated_at=sim_now,
        )
        .on_conflict_do_nothing(index_elements=["store_id"])
    )

    # 2. POS Daily Sales Targets (14 historical days + current sim date)
    for day_offset in range(14):
        target_day = anchor_date - timedelta(days=day_offset)
        db.execute(
            pg_insert(SalesTarget)
            .values(
                id=uuid.uuid4(),
                store_id=store.id,
                target_date=target_day,
                target_amount=Decimal("250.00"),
                created_at=sim_now,
                updated_at=sim_now,
            )
            .on_conflict_do_nothing(index_elements=["store_id", "target_date"])
        )
    db.execute(
        pg_insert(SalesTarget)
        .values(
            id=uuid.uuid4(),
            store_id=store.id,
            target_date=sim_date,
            target_amount=Decimal("500.00"),
            created_at=sim_now,
            updated_at=sim_now,
        )
        .on_conflict_do_nothing(index_elements=["store_id", "target_date"])
    )

    # 3. ERP Suppliers
    for code, name, email, lead in [
        ("SUP-001", "FreshValley Distributors", "orders@freshvalley.example.com", 2),
        ("SUP-002", "Metro Pantry Wholesale", "supply@metropantry.example.com", 4),
    ]:
        db.execute(
            pg_insert(Supplier)
            .values(
                id=uuid.uuid4(),
                store_id=store.id,
                supplier_code=code,
                name=name,
                contact_email=email,
                lead_time_days=lead,
                is_active=True,
                created_at=sim_now,
            )
            .on_conflict_do_nothing(index_elements=["store_id", "supplier_code"])
        )
    sup_1 = db.scalar(
        select(Supplier).where(Supplier.store_id == store.id, Supplier.supplier_code == "SUP-001")
    )
    assert sup_1 is not None

    # 4. WMS Inventory Balances across WH-001 and WH-002
    warehouses = list(
        db.scalars(select(Warehouse).where(Warehouse.store_id == store.id).order_by(Warehouse.code))
    )
    for wh in warehouses:
        for idx, sku in enumerate(skus):
            backroom = 30 + (idx % 5) * 10 if wh.code == "WH-001" else 20 + (idx % 4) * 5
            shelf = 12 + (idx % 3) * 4 if wh.code == "WH-001" else 0
            db.execute(
                pg_insert(InventoryBalance)
                .values(
                    id=uuid.uuid4(),
                    store_id=store.id,
                    warehouse_id=wh.id,
                    sku_id=sku.id,
                    backroom_quantity=backroom,
                    shelf_quantity=shelf,
                    reserved_quantity=0,
                    updated_at=sim_now,
                )
                .on_conflict_do_nothing(index_elements=["store_id", "warehouse_id", "sku_id"])
            )

    # 5. ERP Sample Requisition & Purchase Order
    if skus:
        db.execute(
            pg_insert(PurchaseRequisition)
            .values(
                id=uuid.uuid4(),
                store_id=store.id,
                requisition_ref="REQ-DEMO-001",
                sku_id=skus[0].id,
                supplier_id=sup_1.id,
                requested_quantity=40,
                reason="Baseline demo restock requisition",
                status="pending",
                requested_at=sim_now,
                updated_at=sim_now,
            )
            .on_conflict_do_nothing(index_elements=["store_id", "requisition_ref"])
        )
        db.execute(
            pg_insert(PurchaseOrder)
            .values(
                id=uuid.uuid4(),
                store_id=store.id,
                po_number="PO-DEMO-001",
                requisition_id=None,
                supplier_id=sup_1.id,
                sku_id=skus[1 % len(skus)].id,
                ordered_quantity=50,
                unit_cost=Decimal("2.50"),
                status="in_transit",
                ordered_at=sim_now - timedelta(days=1),
                expected_delivery_at=sim_now + timedelta(days=1),
                received_at=None,
                updated_at=sim_now,
            )
            .on_conflict_do_nothing(index_elements=["store_id", "po_number"])
        )

    # 6. HR Shifts, Availability & Coverage Requirements
    employees = list(
        db.scalars(
            select(Employee).where(Employee.store_id == store.id).order_by(Employee.employee_code)
        )
    )
    shift_start = datetime(2026, 12, 16, 8, 0, 0, tzinfo=UTC)
    shift_end = datetime(2026, 12, 16, 16, 0, 0, tzinfo=UTC)
    if employees and not db.scalar(
        select(EmployeeShift).where(
            EmployeeShift.store_id == store.id, EmployeeShift.shift_date == sim_date
        )
    ):
        for emp in employees[:4]:
            db.add(
                EmployeeShift(
                    store_id=store.id,
                    employee_id=emp.id,
                    shift_date=sim_date,
                    start_time=shift_start,
                    end_time=shift_end,
                    role_required=emp.job_role,
                    status="scheduled",
                )
            )
        for emp in employees:
            db.add(
                EmployeeAvailability(
                    store_id=store.id,
                    employee_id=emp.id,
                    available_date=sim_date,
                    start_time=shift_start,
                    end_time=shift_end,
                    is_available=True,
                )
            )

    db.execute(
        pg_insert(ShiftCoverageRequirement)
        .values(
            id=uuid.uuid4(),
            store_id=store.id,
            shift_date=sim_date,
            window_start=shift_start,
            window_end=shift_end,
            role_required="Cashier",
            required_count=2,
        )
        .on_conflict_do_nothing(
            index_elements=["store_id", "window_start", "window_end", "role_required"]
        )
    )

    # 7. Task & Service Desk Samples
    emp_id = employees[0].id if employees else None
    db.execute(
        pg_insert(OperationalTask)
        .values(
            id=uuid.uuid4(),
            store_id=store.id,
            task_ref="TASK-DEMO-001",
            title="Morning produce shelf check",
            description="Inspect produce freshness and shelf stock levels.",
            assigned_employee_id=emp_id,
            priority="medium",
            status="open",
            due_at=sim_now + timedelta(hours=2),
            escalation_level=0,
            escalated_at=None,
            created_at=sim_now,
            updated_at=sim_now,
        )
        .on_conflict_do_nothing(index_elements=["store_id", "task_ref"])
    )
    db.execute(
        pg_insert(CustomerComplaint)
        .values(
            id=uuid.uuid4(),
            store_id=store.id,
            complaint_ref="COMP-DEMO-001",
            customer_name="Demo Shopper",
            category="stock_availability",
            description="Requested item out of stock on aisle 3.",
            severity="medium",
            reported_at=sim_now,
        )
        .on_conflict_do_nothing(index_elements=["store_id", "complaint_ref"])
    )
    comp = db.scalar(
        select(CustomerComplaint).where(
            CustomerComplaint.store_id == store.id,
            CustomerComplaint.complaint_ref == "COMP-DEMO-001",
        )
    )
    db.execute(
        pg_insert(ServiceTicket)
        .values(
            id=uuid.uuid4(),
            store_id=store.id,
            ticket_ref="TKT-DEMO-001",
            complaint_id=comp.id if comp else None,
            title="Follow up on aisle 3 stock complaint",
            priority="medium",
            status="open",
            assigned_queue="customer_service",
            assigned_employee_id=emp_id,
            sla_due_at=sim_now + timedelta(hours=4),
            created_at=sim_now,
            updated_at=sim_now,
        )
        .on_conflict_do_nothing(index_elements=["store_id", "ticket_ref"])
    )

    # 8. Sample Replayable Events
    if skus:
        db.execute(
            pg_insert(SimulatedEvent)
            .values(
                id=uuid.uuid4(),
                store_id=store.id,
                event_key="EVT-DEMO-POS-001",
                event_type="pos.sale",
                scheduled_at=sim_now + timedelta(hours=1),
                payload_json={
                    "transaction_ref": "POS-EVT-001",
                    "items": [{"sku_id": str(skus[0].id), "quantity": 2}],
                },
                status="pending",
                is_out_of_order=False,
            )
            .on_conflict_do_nothing(index_elements=["store_id", "event_key"])
        )
        db.execute(
            pg_insert(SimulatedEvent)
            .values(
                id=uuid.uuid4(),
                store_id=store.id,
                event_key="EVT-DEMO-DESK-001",
                event_type="desk.customer_complaint",
                scheduled_at=sim_now + timedelta(hours=2),
                payload_json={
                    "complaint_ref": "COMP-EVT-001",
                    "category": "checkout_wait",
                    "description": "Long queue at register 2.",
                    "severity": "high",
                },
                status="pending",
                is_out_of_order=False,
            )
            .on_conflict_do_nothing(index_elements=["store_id", "event_key"])
        )


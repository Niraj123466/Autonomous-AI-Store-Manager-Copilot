"""PostgreSQL integration tests for Milestone 2 compiled query execution on store_manager_test."""

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings
from app.core.security import hash_password
from app.db.session import dispose_analytics_engine
from app.models.organization import Organization
from app.models.sales_record import SalesRecord
from app.models.simulation import SimulatedClock
from app.models.sku import SKU
from app.models.store import Store
from app.models.task_desk import CustomerComplaint
from app.models.user import User
from app.models.warehouse import Warehouse
from app.models.wms import InventoryBalance
from app.schemas.analytics_plan import (
    AnalyticsDateRange,
    AnalyticsFilter,
    AnalyticsMetric,
    AnalyticsOrderBy,
    AnalyticsQueryPlan,
)
from app.services.analytics_query_validator import validate_analytics_query_plan
from app.services.analytics_service import AnalyticsService
from app.services.analytics_sql_compiler import compile_analytics_query


def test_compiled_queries_having_sales_inventory_and_rls(
    test_database_url: str | None,
    test_runtime_database_url: str | None,
    test_analytics_database_url: str | None,
) -> None:
    if not (test_database_url and test_runtime_database_url and test_analytics_database_url):
        pytest.skip("TEST_* database URLs not configured.")

    admin_eng = create_engine(test_database_url, pool_pre_ping=True)
    SessionAdmin = sessionmaker(bind=admin_eng, autoflush=False, autocommit=False)
    tag = uuid.uuid4().hex[:6]

    try:
        with SessionAdmin() as db:
            assert db.execute(text("SELECT current_database()")).scalar() == "store_manager_test"
            org = Organization(code=f"m2-{tag}", name="M2 Org")
            db.add(org)
            db.flush()
            s1 = Store(organization_id=org.id, code=f"M2A{tag[:3]}", name="M2 S1", is_active=True)
            s2 = Store(organization_id=org.id, code=f"M2B{tag[:3]}", name="M2 S2", is_active=True)
            db.add_all([s1, s2])
            db.flush()
            db.add(
                SimulatedClock(
                    store_id=s1.id,
                    timezone="UTC",
                    current_sim_time=datetime(2025, 6, 15, 12, 0, tzinfo=UTC),
                )
            )
            mgr1 = User(
                organization_id=org.id,
                store_id=s1.id,
                email=f"m2-{tag}@example.com",
                full_name="M2 Manager",
                password_hash=hash_password("StrongPassword!123"),
                role="Manager",
                is_active=True,
            )
            wh1 = Warehouse(store_id=s1.id, code="W1", name="Main", warehouse_type="backroom")
            wh2 = Warehouse(store_id=s1.id, code="W2", name="Shelf", warehouse_type="shelf")
            sku1 = SKU(
                store_id=s1.id,
                sku_code="M2-1",
                name="Milk",
                category="dairy",
                unit_price=Decimal("4.00"),
                reorder_level=5,
            )
            sku2 = SKU(
                store_id=s2.id,
                sku_code="M2-2",
                name="Other Milk",
                category="dairy",
                unit_price=Decimal("9.00"),
                reorder_level=5,
            )
            db.add_all([mgr1, wh1, wh2, sku1, sku2])
            db.flush()
            now_dt = datetime(2025, 6, 15, 12, 0, tzinfo=UTC)
            db.add_all(
                [
                    InventoryBalance(
                        store_id=s1.id,
                        warehouse_id=wh1.id,
                        sku_id=sku1.id,
                        backroom_quantity=10,
                        shelf_quantity=0,
                        reserved_quantity=2,
                        updated_at=now_dt,
                    ),
                    InventoryBalance(
                        store_id=s1.id,
                        warehouse_id=wh2.id,
                        sku_id=sku1.id,
                        backroom_quantity=5,
                        shelf_quantity=5,
                        reserved_quantity=0,
                        updated_at=now_dt,
                    ),
                    SalesRecord(
                        store_id=s1.id,
                        sku_id=sku1.id,
                        sale_date=date(2025, 6, 10),
                        external_ref=f"m2-{tag}-1",
                        quantity=3,
                        total_amount=Decimal("12.00"),
                    ),
                    SalesRecord(
                        store_id=s2.id,
                        sku_id=sku2.id,
                        sale_date=date(2025, 6, 10),
                        external_ref=f"m2-{tag}-2",
                        quantity=50,
                        total_amount=Decimal("450.00"),
                    ),
                ]
            )
            # 5 complaints in 'dairy' (>=5 shown) + 2 in 'bakery' (<5 suppressed by HAVING!)
            for i in range(5):
                db.add(
                    CustomerComplaint(
                        store_id=s1.id,
                        complaint_ref=f"m2-{tag}-d{i}",
                        customer_name="Private Name",
                        category="dairy",
                        description="Secret complaint text",
                        severity="high",
                        reported_at=now_dt,
                    )
                )
            for i in range(2):
                db.add(
                    CustomerComplaint(
                        store_id=s1.id,
                        complaint_ref=f"m2-{tag}-b{i}",
                        customer_name="Other Private",
                        category="bakery",
                        description="Secret bakery text",
                        severity="low",
                        reported_at=now_dt,
                    )
                )
            db.commit()
            org_id, s1_id, mgr1_id = org.id, s1.id, mgr1.id

        cfg = Settings(
            app_env="test",
            database_url=test_runtime_database_url,
            migration_database_url=test_database_url,
            analytics_database_url=test_analytics_database_url,
        )
        dispose_analytics_engine()
        svc = AnalyticsService(settings=cfg)
        ctx = SimpleNamespace(
            role="Manager",
            organization_id=org_id,
            store_id=s1_id,
            user_id=mgr1_id,
        )

        # 1. Parameterized sales_inventory query obeys simulated clock, RLS, and no fan-out
        si_plan = AnalyticsQueryPlan(
            dataset="sales_inventory",
            dimensions=["category"],
            metrics=[
                AnalyticsMetric(agg="sum", field="available_quantity", alias="avail"),
                AnalyticsMetric(agg="sum", field="total_revenue", alias="rev"),
            ],
            date_range=AnalyticsDateRange(
                date_field="last_sale_date", relative_period="last_30_days"
            ),
            filters=[AnalyticsFilter(field="category", operator="eq", value="dairy")],
            order_by=[AnalyticsOrderBy(field="rev", direction="desc")],
            limit=10,
        )
        si_compiled = compile_analytics_query(
            validate_analytics_query_plan(
                si_plan, actor_role="Manager", sim_today=date(2025, 6, 15)
            )  # type: ignore[arg-type]
        )
        with SessionAdmin() as app_db:
            si_rows, si_truncated = svc.execute_compiled_query(
                app_db, ctx=ctx, compiled=si_compiled  # type: ignore[arg-type]
            )
        assert si_truncated is False
        assert len(si_rows) == 1
        assert si_rows[0]["avail"] == 18  # (10-2) + (5+5)
        assert Decimal(str(si_rows[0]["rev"])) == Decimal("12.00")  # Store 2's 450.00 isolated!

        # 2. Aggregation-only HAVING COUNT(*) >= 5 suppresses bakery (2) and returns dairy (5)
        cc_plan = AnalyticsQueryPlan(
            dataset="customer_complaints",
            dimensions=["category"],
            metrics=[AnalyticsMetric(agg="count", field="id", alias="cnt")],
        )
        cc_compiled = compile_analytics_query(
            validate_analytics_query_plan(
                cc_plan,
                actor_role="Manager",
                sim_today=date(2025, 6, 15),
                app_env="production",
                configured_min_group_size=5,
            )  # type: ignore[arg-type]
        )
        with SessionAdmin() as app_db:
            cc_rows, _ = svc.execute_compiled_query(
                app_db, ctx=ctx, compiled=cc_compiled  # type: ignore[arg-type]
            )
        assert cc_rows == [{"category": "dairy", "cnt": 5}]
    finally:
        dispose_analytics_engine()
        with admin_eng.begin() as conn:
            for tbl in (
                "customer_complaints",
                "sales_records",
                "inventory_balances",
                "skus",
                "warehouses",
                "simulated_clocks",
            ):
                conn.execute(
                    text(
                        f"DELETE FROM public.{tbl} WHERE store_id IN "
                        "(SELECT id FROM public.stores WHERE organization_id IN "
                        "(SELECT id FROM public.organizations WHERE code = :c))"
                    ),
                    {"c": f"m2-{tag}"},
                )
        admin_eng.dispose()


def test_all_17_catalog_datasets_operators_grains_comparisons_and_sorting(
    test_database_url: str | None,
    test_runtime_database_url: str | None,
    test_analytics_database_url: str | None,
) -> None:
    """Exercise compiled SQL execution on PostgreSQL for all 17 catalog datasets."""
    if not (test_database_url and test_runtime_database_url and test_analytics_database_url):
        pytest.skip("TEST_* database URLs not configured.")

    from app.models.employee import Employee
    from app.models.erp import PurchaseOrder, PurchaseRequisition, Supplier
    from app.models.hr import EmployeeShift, ShiftCoverageRequirement
    from app.models.monitoring import MonitoringFinding, MonitoringRun
    from app.models.pos import POSTransaction, POSTransactionItem, SalesTarget
    from app.models.task_desk import OperationalTask, ServiceTicket
    from app.models.wms import StockMovement, TransferRequest
    from app.schemas.analytics_plan import AnalyticsComparison
    from app.services.analytics_catalog import ANALYTICS_DATASET_CATALOG
    from app.services.analytics_sql_compiler import (
        build_comparison_payload,
        compile_comparison_query,
    )

    admin_eng = create_engine(test_database_url, pool_pre_ping=True)
    SessionAdmin = sessionmaker(bind=admin_eng, autoflush=False, autocommit=False)
    tag = uuid.uuid4().hex[:6]
    sim_today = date(2025, 6, 15)
    t0 = datetime(2025, 6, 10, 10, 0, tzinfo=UTC)
    t1 = datetime(2025, 6, 14, 15, 0, tzinfo=UTC)

    try:
        with SessionAdmin() as db:
            assert db.execute(text("SELECT current_database()")).scalar() == "store_manager_test"
            org = Organization(code=f"m2all-{tag}", name="M2 All Datasets Org")
            db.add(org)
            db.flush()
            s1 = Store(organization_id=org.id, code=f"A{tag[:5]}", name="Store A", is_active=True)
            s2 = Store(organization_id=org.id, code=f"B{tag[:5]}", name="Store B", is_active=True)
            db.add_all([s1, s2])
            db.flush()
            db.add(
                SimulatedClock(
                    store_id=s1.id,
                    timezone="UTC",
                    current_sim_time=datetime(2025, 6, 15, 12, 0, tzinfo=UTC),
                )
            )
            mgr1 = User(
                organization_id=org.id,
                store_id=s1.id,
                email=f"m2all-{tag}@example.com",
                full_name="M2 All Manager",
                password_hash=hash_password("StrongPassword!123"),
                role="Manager",
                is_active=True,
            )
            wh1 = Warehouse(store_id=s1.id, code="W1", name="Main", warehouse_type="backroom")
            wh2 = Warehouse(store_id=s1.id, code="W2", name="Floor", warehouse_type="shelf")
            sku_milk = SKU(
                store_id=s1.id,
                sku_code="MLK-1",
                name="Organic Milk",
                category="dairy",
                unit_price=Decimal("4.00"),
                reorder_level=5,
            )
            sku_bread = SKU(
                store_id=s1.id,
                sku_code="BRD-1",
                name="Wheat Bread",
                category="bakery",
                unit_price=Decimal("3.00"),
                reorder_level=4,
            )
            sku_s2 = SKU(
                store_id=s2.id,
                sku_code="OTH-1",
                name="Store2 Item",
                category="dairy",
                unit_price=Decimal("99.00"),
                reorder_level=1,
            )
            sup = Supplier(
                store_id=s1.id,
                supplier_code=f"SUP-{tag[:3]}",
                name="Fresh Supplier",
                contact_email=f"sup-{tag}@example.com",
                lead_time_days=3,
                is_active=True,
            )
            db.add_all([mgr1, wh1, wh2, sku_milk, sku_bread, sku_s2, sup])
            db.flush()

            # Inventory & sales across multiple days/months for grains, comparisons, and sorting
            db.add_all(
                [
                    InventoryBalance(
                        store_id=s1.id,
                        warehouse_id=wh1.id,
                        sku_id=sku_milk.id,
                        backroom_quantity=20,
                        shelf_quantity=5,
                        reserved_quantity=3,
                        updated_at=t1,
                    ),
                    InventoryBalance(
                        store_id=s1.id,
                        warehouse_id=wh2.id,
                        sku_id=sku_bread.id,
                        backroom_quantity=10,
                        shelf_quantity=6,
                        reserved_quantity=1,
                        updated_at=t1,
                    ),
                    SalesRecord(
                        store_id=s1.id,
                        sku_id=sku_milk.id,
                        sale_date=date(2025, 5, 10),
                        external_ref=f"m2a-{tag}-may",
                        quantity=10,
                        total_amount=Decimal("40.00"),
                    ),
                    SalesRecord(
                        store_id=s1.id,
                        sku_id=sku_milk.id,
                        sale_date=date(2025, 6, 10),
                        external_ref=f"m2a-{tag}-j10",
                        quantity=5,
                        total_amount=Decimal("20.00"),
                    ),
                    SalesRecord(
                        store_id=s1.id,
                        sku_id=sku_bread.id,
                        sale_date=date(2025, 6, 14),
                        external_ref=f"m2a-{tag}-j14",
                        quantity=4,
                        total_amount=Decimal("12.00"),
                    ),
                    # Cross-store record that MUST be isolated by RLS
                    SalesRecord(
                        store_id=s2.id,
                        sku_id=sku_s2.id,
                        sale_date=date(2025, 6, 14),
                        external_ref=f"m2a-{tag}-s2",
                        quantity=50,
                        total_amount=Decimal("4950.00"),
                    ),
                    SalesTarget(
                        store_id=s1.id,
                        target_date=date(2025, 6, 14),
                        target_amount=Decimal("100.00"),
                    ),
                ]
            )

            # POS transactions + line items
            tx = POSTransaction(
                store_id=s1.id,
                transaction_ref=f"TX-{tag}",
                transaction_type="sale",
                occurred_at=t1,
                total_amount=Decimal("20.00"),
            )
            db.add(tx)
            db.flush()
            db.add(
                POSTransactionItem(
                    store_id=s1.id,
                    transaction_id=tx.id,
                    sku_id=sku_milk.id,
                    quantity=5,
                    unit_price=Decimal("4.00"),
                    line_total=Decimal("20.00"),
                )
            )

            # Stock movements, POs (one received_at IS NULL, one non-null), requisitions, transfers
            req = PurchaseRequisition(
                store_id=s1.id,
                requisition_ref=f"PR-{tag}",
                sku_id=sku_milk.id,
                supplier_id=sup.id,
                requested_quantity=15,
                reason="Restock",
                status="pending",
                requested_at=t0,
                updated_at=t0,
            )
            db.add(req)
            db.flush()
            db.add_all(
                [
                    StockMovement(
                        store_id=s1.id,
                        sku_id=sku_milk.id,
                        from_warehouse_id=wh1.id,
                        to_warehouse_id=wh2.id,
                        movement_type="replenishment",
                        quantity_delta=5,
                        reason="Restock shelf",
                        occurred_at=t1,
                    ),
                    PurchaseOrder(
                        store_id=s1.id,
                        po_number=f"PO-{tag}-1",
                        requisition_id=req.id,
                        supplier_id=sup.id,
                        sku_id=sku_milk.id,
                        ordered_quantity=15,
                        unit_cost=Decimal("2.50"),
                        status="ordered",
                        ordered_at=t0,
                        expected_delivery_at=t1,
                        received_at=None,
                        updated_at=t0,
                    ),
                    PurchaseOrder(
                        store_id=s1.id,
                        po_number=f"PO-{tag}-2",
                        supplier_id=sup.id,
                        sku_id=sku_bread.id,
                        ordered_quantity=20,
                        unit_cost=Decimal("1.50"),
                        status="received",
                        ordered_at=t0,
                        expected_delivery_at=t1,
                        received_at=t1,
                        updated_at=t1,
                    ),
                    TransferRequest(
                        store_id=s1.id,
                        transfer_ref=f"TR-{tag}",
                        from_warehouse_id=wh1.id,
                        to_warehouse_id=wh2.id,
                        sku_id=sku_milk.id,
                        requested_quantity=5,
                        reason="Shelf replenishment",
                        status="pending",
                        created_at=t0,
                        updated_at=t0,
                    ),
                ]
            )

            # Shifts + requirements
            emp = Employee(
                store_id=s1.id,
                employee_code=f"EMP-{tag[:3]}",
                full_name="Test Cashier",
                job_role="cashier",
                is_active=True,
            )
            db.add(emp)
            db.flush()
            shift_start = datetime(2025, 6, 14, 9, 0, tzinfo=UTC)
            shift_end = datetime(2025, 6, 14, 17, 0, tzinfo=UTC)
            db.add_all(
                [
                    EmployeeShift(
                        store_id=s1.id,
                        employee_id=emp.id,
                        shift_date=date(2025, 6, 14),
                        start_time=shift_start,
                        end_time=shift_end,
                        role_required="cashier",
                        status="scheduled",
                    ),
                    ShiftCoverageRequirement(
                        store_id=s1.id,
                        shift_date=date(2025, 6, 14),
                        window_start=shift_start,
                        window_end=shift_end,
                        role_required="cashier",
                        required_count=3,
                    ),
                ]
            )

            # Monitoring run + finding
            mrun = MonitoringRun(
                organization_id=org.id,
                store_id=s1.id,
                trigger_type="manual",
                status="completed",
                evaluated_at_sim_time=t1,
                findings_created=1,
                findings_resolved=0,
            )
            db.add(mrun)
            db.flush()
            db.add(
                MonitoringFinding(
                    organization_id=org.id,
                    store_id=s1.id,
                    activity_id="MON-01",
                    dedup_key=f"dk-{tag}",
                    target_entity_type="store",
                    target_entity_id=str(s1.id),
                    severity="high",
                    status="open",
                    title="Sales drop",
                    business_impact="Lower daily revenue",
                    evidence_json={"delta": -20},
                    recommended_actions_json=[],
                    first_detected_run_id=mrun.id,
                    last_observed_run_id=mrun.id,
                    first_detected_at=t0,
                    last_observed_at=t1,
                )
            )

            # Confidential agg-only: 5 complaints, 5 tasks, 5 tickets (all >=5) + 2 low (<5)
            for i in range(5):
                db.add(
                    CustomerComplaint(
                        store_id=s1.id,
                        complaint_ref=f"CC-{tag}-{i}",
                        customer_name="Private",
                        category="dairy",
                        description="Hidden",
                        severity="high",
                        reported_at=t1,
                    )
                )
                db.add(
                    OperationalTask(
                        store_id=s1.id,
                        task_ref=f"OT-{tag}-{i}",
                        title="Hidden Task",
                        description="Hidden",
                        priority="high",
                        status="open",
                        escalation_level=1,
                        due_at=t1,
                        created_at=t0,
                        updated_at=t0,
                    )
                )
                db.add(
                    ServiceTicket(
                        store_id=s1.id,
                        ticket_ref=f"ST-{tag}-{i}",
                        title="Hidden Ticket",
                        priority="high",
                        status="open",
                        assigned_queue="ops",
                        sla_due_at=t1,
                        created_at=t0,
                        updated_at=t0,
                    )
                )
            for i in range(2):
                db.add(
                    ServiceTicket(
                        store_id=s1.id,
                        ticket_ref=f"ST-{tag}-low-{i}",
                        title="Hidden Low",
                        priority="low",
                        status="closed",
                        assigned_queue="billing",
                        sla_due_at=t1,
                        created_at=t0,
                        updated_at=t0,
                    )
                )
            db.commit()
            org_id, s1_id, mgr1_id = org.id, s1.id, mgr1.id

        cfg = Settings(
            app_env="test",
            database_url=test_runtime_database_url,
            migration_database_url=test_database_url,
            analytics_database_url=test_analytics_database_url,
        )
        dispose_analytics_engine()
        svc = AnalyticsService(settings=cfg)
        ctx = SimpleNamespace(
            role="Manager",
            organization_id=org_id,
            store_id=s1_id,
            user_id=mgr1_id,
        )

        def run_plan(plan: AnalyticsQueryPlan) -> tuple[list[dict[str, object]], bool]:
            validated = validate_analytics_query_plan(
                plan,
                actor_role="Manager",
                sim_today=sim_today,
                app_env="production",
                configured_min_group_size=5,
            )
            assert validated is not None
            compiled = compile_analytics_query(validated)
            with SessionAdmin() as app_db:
                return svc.execute_compiled_query(
                    app_db, ctx=ctx, compiled=compiled  # type: ignore[arg-type]
                )

        # Cover all 17 catalog datasets directly
        dataset_plans: dict[str, AnalyticsQueryPlan] = {
            "daily_sales": AnalyticsQueryPlan(
                dataset="daily_sales",
                dimensions=["category"],
                metrics=[
                    AnalyticsMetric(agg="sum", field="total_amount", alias="rev"),
                    AnalyticsMetric(agg="avg", field="quantity", alias="avg_qty"),
                    AnalyticsMetric(agg="count_distinct", field="sku_code", alias="distinct_skus"),
                    AnalyticsMetric(agg="min", field="sale_date", alias="first_sale"),
                    AnalyticsMetric(agg="max", field="sale_date", alias="last_sale"),
                ],
                order_by=[
                    AnalyticsOrderBy(field="rev", direction="desc"),
                    AnalyticsOrderBy(field="category", direction="asc"),
                ],
            ),
            "pos_transactions": AnalyticsQueryPlan(
                dataset="pos_transactions",
                dimensions=["transaction_type"],
                metrics=[
                    AnalyticsMetric(agg="count", field="id", alias="tx_cnt"),
                    AnalyticsMetric(agg="sum", field="total_amount", alias="tx_sum"),
                ],
            ),
            "pos_transaction_items": AnalyticsQueryPlan(
                dataset="pos_transaction_items",
                dimensions=["category"],
                metrics=[AnalyticsMetric(agg="sum", field="line_total", alias="item_rev")],
            ),
            "inventory_health": AnalyticsQueryPlan(
                dataset="inventory_health",
                dimensions=["warehouse_name", "category"],
                metrics=[AnalyticsMetric(agg="sum", field="available_quantity", alias="avail")],
            ),
            "sku_catalog": AnalyticsQueryPlan(
                dataset="sku_catalog",
                dimensions=["category"],
                metrics=[AnalyticsMetric(agg="count", field="sku_code", alias="sku_cnt")],
            ),
            "sales_targets": AnalyticsQueryPlan(
                dataset="sales_targets",
                dimensions=["target_date"],
                metrics=[AnalyticsMetric(agg="sum", field="target_amount", alias="tgt")],
            ),
            "stock_movements": AnalyticsQueryPlan(
                dataset="stock_movements",
                dimensions=["movement_type"],
                metrics=[AnalyticsMetric(agg="sum", field="quantity_delta", alias="delta")],
            ),
            "purchase_orders": AnalyticsQueryPlan(
                dataset="purchase_orders",
                dimensions=["supplier_name", "status"],
                metrics=[AnalyticsMetric(agg="sum", field="ordered_quantity", alias="qty")],
            ),
            "purchase_orders_enriched": AnalyticsQueryPlan(
                dataset="purchase_orders_enriched",
                dimensions=["category", "status"],
                metrics=[AnalyticsMetric(agg="sum", field="line_total", alias="po_total")],
            ),
            "suppliers": AnalyticsQueryPlan(
                dataset="suppliers",
                dimensions=["supplier_code", "name"],
                metrics=[AnalyticsMetric(agg="avg", field="lead_time_days", alias="lead")],
                filters=[AnalyticsFilter(field="is_active", operator="eq", value=True)],
            ),
            "sales_vs_targets": AnalyticsQueryPlan(
                dataset="sales_vs_targets",
                dimensions=["sale_date"],
                metrics=[
                    AnalyticsMetric(agg="sum", field="actual_sales", alias="actual"),
                    AnalyticsMetric(agg="sum", field="target_amount", alias="target"),
                    AnalyticsMetric(agg="sum", field="variance_amount", alias="var"),
                ],
            ),
            "shift_coverage_gap": AnalyticsQueryPlan(
                dataset="shift_coverage_gap",
                dimensions=["shift_date", "role_required"],
                metrics=[
                    AnalyticsMetric(agg="sum", field="scheduled_count", alias="sched"),
                    AnalyticsMetric(agg="sum", field="required_count", alias="req"),
                    AnalyticsMetric(agg="sum", field="gap_count", alias="gap"),
                ],
            ),
            "purchase_requisitions": AnalyticsQueryPlan(
                dataset="purchase_requisitions",
                dimensions=["status"],
                metrics=[AnalyticsMetric(agg="sum", field="requested_quantity", alias="req_qty")],
            ),
            "transfer_requests": AnalyticsQueryPlan(
                dataset="transfer_requests",
                dimensions=["status"],
                metrics=[AnalyticsMetric(agg="sum", field="requested_quantity", alias="tr_qty")],
            ),
            "shift_coverage": AnalyticsQueryPlan(
                dataset="shift_coverage",
                dimensions=["role_required", "status"],
                metrics=[AnalyticsMetric(agg="count", field="id", alias="shifts")],
            ),
            "shift_coverage_requirements": AnalyticsQueryPlan(
                dataset="shift_coverage_requirements",
                dimensions=["role_required"],
                metrics=[AnalyticsMetric(agg="sum", field="required_count", alias="needed")],
            ),
            "monitoring_findings": AnalyticsQueryPlan(
                dataset="monitoring_findings",
                dimensions=["severity", "status"],
                metrics=[AnalyticsMetric(agg="count", field="id", alias="findings")],
            ),
            "operational_tasks": AnalyticsQueryPlan(
                dataset="operational_tasks",
                dimensions=["priority", "status"],
                metrics=[AnalyticsMetric(agg="count", field="id", alias="task_cnt")],
            ),
            "customer_complaints": AnalyticsQueryPlan(
                dataset="customer_complaints",
                dimensions=["category"],
                metrics=[AnalyticsMetric(agg="count", field="id", alias="comp_cnt")],
            ),
            "service_tickets": AnalyticsQueryPlan(
                dataset="service_tickets",
                dimensions=["priority", "assigned_queue"],
                metrics=[AnalyticsMetric(agg="count", field="id", alias="tkt_cnt")],
            ),
            "sales_inventory": AnalyticsQueryPlan(
                dataset="sales_inventory",
                dimensions=["category"],
                metrics=[AnalyticsMetric(agg="sum", field="total_revenue", alias="rev")],
                date_range=AnalyticsDateRange(
                    date_field="last_sale_date", relative_period="last_30_days"
                ),
            ),
        }
        assert set(dataset_plans.keys()) == set(ANALYTICS_DATASET_CATALOG.keys())
        for ds_key, ds_plan in dataset_plans.items():
            rows, trunc = run_plan(ds_plan)
            assert trunc is False
            assert len(rows) >= 1, f"Expected rows for dataset {ds_key}"

        # Privacy check on service_tickets: low/billing group (2 rows) suppressed
        st_rows, _ = run_plan(dataset_plans["service_tickets"])
        assert st_rows == [{"priority": "high", "assigned_queue": "ops", "tkt_cnt": 5}]

        # Filter operators: neq, gt, gte, lt, lte, in, between, ilike_prefix, is_null, is_not_null
        rows_multi_and, _ = run_plan(
            AnalyticsQueryPlan(
                dataset="daily_sales",
                dimensions=["sku_code"],
                metrics=[AnalyticsMetric(agg="sum", field="quantity", alias="qty")],
                filters=[
                    AnalyticsFilter(field="category", operator="neq", value="bakery"),
                    AnalyticsFilter(field="quantity", operator="gt", value=4),
                    AnalyticsFilter(field="quantity", operator="gte", value=5),
                    AnalyticsFilter(field="quantity", operator="lt", value=20),
                    AnalyticsFilter(field="quantity", operator="lte", value=10),
                    AnalyticsFilter(field="category", operator="in", value=["dairy", "produce"]),
                    AnalyticsFilter(field="total_amount", operator="between", value=[15, 50]),
                    AnalyticsFilter(field="sku_name", operator="ilike_prefix", value="organic"),
                ],
            )
        )
        assert rows_multi_and == [{"sku_code": "MLK-1", "qty": 15}]

        rows_null, _ = run_plan(
            AnalyticsQueryPlan(
                dataset="purchase_orders",
                dimensions=["status"],
                metrics=[AnalyticsMetric(agg="count", field="po_number", alias="cnt")],
                filters=[AnalyticsFilter(field="received_at", operator="is_null")],
            )
        )
        assert rows_null == [{"status": "ordered", "cnt": 1}]

        rows_not_null, _ = run_plan(
            AnalyticsQueryPlan(
                dataset="purchase_orders",
                dimensions=["status"],
                metrics=[AnalyticsMetric(agg="count", field="po_number", alias="cnt")],
                filters=[AnalyticsFilter(field="received_at", operator="is_not_null")],
            )
        )
        assert rows_not_null == [{"status": "received", "cnt": 1}]

        # date_grain: day, week, month (with metrics + without metrics)
        # 2025-06-10 (Tue) and 2025-06-14 (Sat) share the ISO week starting 2025-06-09.
        for grain, expected_count in (("day", 3), ("week", 2), ("month", 2)):
            g_rows, _ = run_plan(
                AnalyticsQueryPlan(
                    dataset="daily_sales",
                    dimensions=["sale_date"],
                    date_grain=grain,  # type: ignore[arg-type]
                    metrics=[AnalyticsMetric(agg="sum", field="total_amount", alias="rev")],
                )
            )
            assert len(g_rows) == expected_count

        grain_no_metric_rows, _ = run_plan(
            AnalyticsQueryPlan(
                dataset="daily_sales",
                dimensions=["sale_date"],
                date_grain="month",
                order_by=[AnalyticsOrderBy(field="sale_date", direction="asc")],
            )
        )
        assert len(grain_no_metric_rows) == 2

        # Truncation via limit + 1
        trunc_rows, is_trunc = run_plan(
            AnalyticsQueryPlan(
                dataset="daily_sales",
                dimensions=["sku_code"],
                metrics=[AnalyticsMetric(agg="sum", field="total_amount", alias="rev")],
                order_by=[AnalyticsOrderBy(field="rev", direction="desc")],
                limit=1,
            )
        )
        assert is_trunc is True
        assert len(trunc_rows) == 1
        assert trunc_rows[0]["sku_code"] == "MLK-1"

        # Empty-result behavior
        empty_rows, empty_trunc = run_plan(
            AnalyticsQueryPlan(
                dataset="daily_sales",
                dimensions=["category"],
                metrics=[AnalyticsMetric(agg="sum", field="total_amount", alias="rev")],
                filters=[AnalyticsFilter(field="category", operator="eq", value="nonexistent")],
            )
        )
        assert empty_rows == []
        assert empty_trunc is False

        # Custom-range & grouped comparison
        comp_plan = AnalyticsQueryPlan(
            dataset="daily_sales",
            dimensions=["category"],
            metrics=[AnalyticsMetric(agg="sum", field="total_amount", alias="rev")],
            date_range=AnalyticsDateRange(
                date_field="sale_date", start_date="2025-06-01", end_date="2025-06-15"
            ),
            comparison=AnalyticsComparison(
                type="custom_range", start_date="2025-05-01", end_date="2025-05-31"
            ),
        )
        comp_val = validate_analytics_query_plan(
            comp_plan, actor_role="Manager", sim_today=sim_today
        )
        assert comp_val is not None
        cur_compiled = compile_analytics_query(comp_val)
        prev_compiled = compile_comparison_query(comp_val)
        assert prev_compiled is not None
        with SessionAdmin() as app_db:
            cur_rows, _ = svc.execute_compiled_query(
                app_db, ctx=ctx, compiled=cur_compiled  # type: ignore[arg-type]
            )
            prev_rows, prev_trunc = svc.execute_compiled_query(
                app_db, ctx=ctx, compiled=prev_compiled  # type: ignore[arg-type]
            )
        comp_payload = build_comparison_payload(
            comp_val,
            current_rows=cur_rows,
            previous_rows=prev_rows,
            previous_truncated=prev_trunc,
        )
        by_cat = {
            g["dimensions"]["category"]: g["changes"]["rev"]
            for g in comp_payload["group_comparisons"]
        }
        assert by_cat["dairy"]["delta"] == "-20.00"
        assert by_cat["dairy"]["pct_change"] == "-50.00"
        assert by_cat["bakery"]["previous"] is None

        # Milestone C: ilike_contains, HAVING threshold, calculated_metrics, privacy on v_suppliers
        from sqlalchemy.exc import DBAPIError

        from app.schemas.analytics_plan import (
            AnalyticsCalculatedMetric,
            AnalyticsHavingFilter,
        )

        rows_contains, _ = run_plan(
            AnalyticsQueryPlan(
                dataset="daily_sales",
                dimensions=["store_name", "sku_name"],
                metrics=[AnalyticsMetric(agg="sum", field="total_amount", alias="rev")],
                calculated_metrics=[
                    AnalyticsCalculatedMetric(key="revenue_per_unit", alias="rpu")
                ],
                filters=[
                    AnalyticsFilter(field="sku_name", operator="ilike_contains", value="milk")
                ],
                having=[AnalyticsHavingFilter(metric="rev", operator="gt", value=50)],
            )
        )
        assert len(rows_contains) == 1
        assert rows_contains[0]["store_name"] == "Store A"
        assert Decimal(str(rows_contains[0]["rev"])) == Decimal("60.00")
        assert Decimal(str(rows_contains[0]["rpu"])) == Decimal("4.00")

        po_calc, _ = run_plan(
            AnalyticsQueryPlan(
                dataset="purchase_orders",
                dimensions=["supplier_name"],
                calculated_metrics=[AnalyticsCalculatedMetric(key="total_po_spend", alias="spend")],
            )
        )
        assert Decimal(str(po_calc[0]["spend"])) == Decimal("67.50")  # 15*2.50 + 20*1.50

        svt_calc, _ = run_plan(
            AnalyticsQueryPlan(
                dataset="sales_vs_targets",
                dimensions=["sale_date"],
                calculated_metrics=[
                    AnalyticsCalculatedMetric(key="target_variance", alias="var"),
                    AnalyticsCalculatedMetric(key="target_attainment_pct", alias="att"),
                ],
                filters=[AnalyticsFilter(field="sale_date", operator="eq", value="2025-06-14")],
            )
        )
        assert Decimal(str(svt_calc[0]["var"])) == Decimal("-88.00")  # 12 - 100
        assert Decimal(str(svt_calc[0]["att"])) == Decimal("12.00")

        gap_calc, _ = run_plan(
            AnalyticsQueryPlan(
                dataset="shift_coverage_gap",
                dimensions=["role_required"],
                calculated_metrics=[
                    AnalyticsCalculatedMetric(key="staffing_gap", alias="gap"),
                    AnalyticsCalculatedMetric(key="coverage_pct", alias="cov"),
                ],
            )
        )
        assert gap_calc[0]["gap"] == -2  # 1 scheduled - 3 required
        assert Decimal(str(gap_calc[0]["cov"])) == Decimal("33.33")

        # Staffing shortage vs surplus vs full overview filtering on v_shift_coverage_gap
        shortage_rows, _ = run_plan(
            AnalyticsQueryPlan(
                dataset="shift_coverage_gap",
                dimensions=["shift_date", "role_required"],
                metrics=[
                    AnalyticsMetric(agg="sum", field="scheduled_count", alias="scheduled"),
                    AnalyticsMetric(agg="sum", field="required_count", alias="required"),
                    AnalyticsMetric(agg="sum", field="gap_count", alias="gap_count"),
                ],
                filters=[AnalyticsFilter(field="gap_count", operator="lt", value=0)],
                date_range=AnalyticsDateRange(
                    date_field="shift_date", relative_period="this_month"
                ),
            )
        )
        assert len(shortage_rows) == 1
        assert shortage_rows[0]["role_required"] == "cashier"
        assert shortage_rows[0]["gap_count"] == -2

        surplus_rows, _ = run_plan(
            AnalyticsQueryPlan(
                dataset="shift_coverage_gap",
                dimensions=["shift_date", "role_required"],
                metrics=[
                    AnalyticsMetric(agg="sum", field="scheduled_count", alias="scheduled"),
                    AnalyticsMetric(agg="sum", field="required_count", alias="required"),
                    AnalyticsMetric(agg="sum", field="gap_count", alias="gap_count"),
                ],
                filters=[AnalyticsFilter(field="gap_count", operator="gt", value=0)],
                date_range=AnalyticsDateRange(
                    date_field="shift_date", relative_period="this_month"
                ),
            )
        )
        assert surplus_rows == []

        overview_rows, _ = run_plan(
            AnalyticsQueryPlan(
                dataset="shift_coverage_gap",
                dimensions=["shift_date", "role_required"],
                metrics=[
                    AnalyticsMetric(agg="sum", field="scheduled_count", alias="scheduled"),
                    AnalyticsMetric(agg="sum", field="required_count", alias="required"),
                    AnalyticsMetric(agg="sum", field="gap_count", alias="gap_count"),
                ],
                date_range=AnalyticsDateRange(
                    date_field="shift_date", relative_period="this_month"
                ),
            )
        )
        assert len(overview_rows) == 1
        assert overview_rows[0]["gap_count"] == -2

        si_calc, _ = run_plan(
            AnalyticsQueryPlan(
                dataset="sales_inventory",
                dimensions=["category"],
                calculated_metrics=[
                    AnalyticsCalculatedMetric(key="sell_through_pct", alias="st_pct")
                ],
                date_range=AnalyticsDateRange(
                    date_field="last_sale_date", relative_period="last_30_days"
                ),
            )
        )
        assert len(si_calc) == 2

        pos_calc, _ = run_plan(
            AnalyticsQueryPlan(
                dataset="pos_transactions",
                calculated_metrics=[
                    AnalyticsCalculatedMetric(key="avg_transaction_value", alias="aov")
                ],
            )
        )
        assert Decimal(str(pos_calc[0]["aov"])) == Decimal("20.00")

        # Verify v_suppliers excludes contact_email and analytics_readonly cannot read it
        with admin_eng.connect() as conn:
            sup_cols = {
                r[0]
                for r in conn.execute(
                    text(
                        "SELECT column_name FROM information_schema.columns "
                        "WHERE table_schema='analytics' AND table_name='v_suppliers'"
                    )
                ).fetchall()
            }
            assert "contact_email" not in sup_cols
            assert {"supplier_code", "name", "lead_time_days", "is_active"}.issubset(sup_cols)
            for v in (
                "v_suppliers",
                "v_purchase_orders_enriched",
                "v_sales_vs_targets",
                "v_shift_coverage_gap",
            ):
                relopts = conn.execute(
                    text(
                        "SELECT c.reloptions FROM pg_class c "
                        "JOIN pg_namespace n ON n.oid = c.relnamespace "
                        "WHERE n.nspname = 'analytics' AND c.relname = :v"
                    ),
                    {"v": v},
                ).scalar()
                assert relopts and "security_invoker=true" in relopts

        ana_eng = create_engine(test_analytics_database_url, pool_pre_ping=True)
        try:
            with ana_eng.connect() as conn, pytest.raises(DBAPIError):
                conn.execute(text("SELECT contact_email FROM public.suppliers LIMIT 1"))
        finally:
            ana_eng.dispose()
    finally:
        dispose_analytics_engine()
        with admin_eng.begin() as conn:
            for tbl in (
                "service_tickets",
                "operational_tasks",
                "customer_complaints",
                "monitoring_findings",
                "monitoring_runs",
                "shift_coverage_requirements",
                "employee_shifts",
                "employees",
                "transfer_requests",
                "purchase_orders",
                "purchase_requisitions",
                "stock_movements",
                "pos_transaction_items",
                "pos_transactions",
                "sales_targets",
                "sales_records",
                "inventory_balances",
                "suppliers",
                "skus",
                "warehouses",
                "simulated_clocks",
            ):
                conn.execute(
                    text(
                        f"DELETE FROM public.{tbl} WHERE store_id IN "
                        "(SELECT id FROM public.stores WHERE organization_id IN "
                        "(SELECT id FROM public.organizations WHERE code = :c))"
                    ),
                    {"c": f"m2all-{tag}"},
                )
        admin_eng.dispose()


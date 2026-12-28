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


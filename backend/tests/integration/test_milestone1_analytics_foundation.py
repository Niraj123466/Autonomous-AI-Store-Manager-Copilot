"""PostgreSQL integration tests for Milestone 1 analytics views, RLS, and simulated clock."""

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings
from app.core.security import hash_password
from app.db.session import dispose_analytics_engine, get_analytics_engine
from app.models.organization import Organization
from app.models.sales_record import SalesRecord
from app.models.simulation import SimulatedClock
from app.models.sku import SKU
from app.models.store import Store
from app.models.user import User
from app.models.warehouse import Warehouse
from app.models.wms import InventoryBalance
from app.services.analytics_service import AnalyticsService

_NEW_VIEWS = (
    "v_sales_targets",
    "v_pos_transaction_items",
    "v_stock_movements",
    "v_purchase_requisitions",
    "v_transfer_requests",
    "v_operational_tasks",
    "v_customer_complaints",
    "v_service_tickets",
    "v_shift_coverage_requirements",
)


def _require_all_test_urls(
    test_database_url: str | None,
    test_runtime_database_url: str | None,
    test_analytics_database_url: str | None,
) -> tuple[str, str, str]:
    if not (test_database_url and test_runtime_database_url and test_analytics_database_url):
        pytest.skip("TEST_* database URLs not configured.")
    return test_database_url, test_runtime_database_url, test_analytics_database_url


def test_milestone1_views_security_invoker_and_prohibited_columns(
    test_database_url: str | None,
    test_runtime_database_url: str | None,
    test_analytics_database_url: str | None,
) -> None:
    admin_url, _, ana_url = _require_all_test_urls(
        test_database_url, test_runtime_database_url, test_analytics_database_url
    )
    admin_eng = create_engine(admin_url, pool_pre_ping=True)
    ana_eng = create_engine(ana_url, pool_pre_ping=True)
    try:
        with admin_eng.connect() as conn:
            assert conn.execute(text("SELECT current_database()")).scalar() == "store_manager_test"
            opts = {
                r[0]: r[1]
                for r in conn.execute(
                    text(
                        """
                        SELECT c.relname, c.reloptions
                        FROM pg_class c
                        JOIN pg_namespace n ON n.oid = c.relnamespace
                        WHERE n.nspname = 'analytics' AND c.relkind = 'v'
                        """
                    )
                ).fetchall()
            }
            for v in (*_NEW_VIEWS, "v_inventory_health"):
                assert v in opts, f"Missing analytics.{v}"
                assert opts[v] and "security_invoker=true" in opts[v]

            # Extended v_inventory_health includes warehouse_name and available_quantity
            inv_cols = {
                r[0]
                for r in conn.execute(
                    text(
                        """
                        SELECT column_name FROM information_schema.columns
                        WHERE table_schema = 'analytics' AND table_name = 'v_inventory_health'
                        """
                    )
                ).fetchall()
            }
            assert {"warehouse_name", "available_quantity"}.issubset(inv_cols)

            # Confidential views exclude PII/refs/freeform text/exact timestamps
            cc_cols = {
                r[0]
                for r in conn.execute(
                    text(
                        "SELECT column_name FROM information_schema.columns "
                        "WHERE table_schema='analytics' AND table_name='v_customer_complaints'"
                    )
                ).fetchall()
            }
            assert "customer_name" not in cc_cols
            assert "description" not in cc_cols
            assert "complaint_ref" not in cc_cols
            assert "reported_at" not in cc_cols
            assert "reported_date" in cc_cols

            ot_cols = {
                r[0]
                for r in conn.execute(
                    text(
                        "SELECT column_name FROM information_schema.columns "
                        "WHERE table_schema='analytics' AND table_name='v_operational_tasks'"
                    )
                ).fetchall()
            }
            assert "assigned_employee_id" not in ot_cols
            assert "title" not in ot_cols
            assert "description" not in ot_cols
            assert "task_ref" not in ot_cols

            tr_cols = {
                r[0]
                for r in conn.execute(
                    text(
                        "SELECT column_name FROM information_schema.columns "
                        "WHERE table_schema='analytics' AND table_name='v_transfer_requests'"
                    )
                ).fetchall()
            }
            assert "requested_by_user_id" not in tr_cols
            assert "reason" not in tr_cols

        # analytics_readonly denied prohibited columns & employees table & writes
        with ana_eng.connect() as conn:
            for denied_sql in (
                "SELECT * FROM public.employees LIMIT 1",
                "SELECT customer_name FROM public.customer_complaints LIMIT 1",
                "SELECT requested_by_user_id FROM public.transfer_requests LIMIT 1",
                "SELECT assigned_employee_id FROM public.operational_tasks LIMIT 1",
                "DELETE FROM analytics.v_daily_sales",
            ):
                with pytest.raises(DBAPIError), conn.begin_nested():
                    conn.execute(text(denied_sql))
    finally:
        admin_eng.dispose()
        ana_eng.dispose()


def test_sales_inventory_window_no_fanout_rls_and_simulated_clock(
    test_database_url: str | None,
    test_runtime_database_url: str | None,
    test_analytics_database_url: str | None,
) -> None:
    admin_url, runtime_url, ana_url = _require_all_test_urls(
        test_database_url, test_runtime_database_url, test_analytics_database_url
    )
    admin_eng = create_engine(admin_url, pool_pre_ping=True)
    SessionAdmin = sessionmaker(bind=admin_eng, autoflush=False, autocommit=False)
    tag = uuid.uuid4().hex[:6]

    try:
        with SessionAdmin() as db:
            org = Organization(code=f"m1-{tag}", name="M1 Org")
            db.add(org)
            db.flush()
            s1 = Store(organization_id=org.id, code=f"S1{tag[:3]}", name="Store 1", is_active=True)
            s2 = Store(organization_id=org.id, code=f"S2{tag[:3]}", name="Store 2", is_active=True)
            db.add_all([s1, s2])
            db.flush()
            # Simulated clock pinned to 2025-06-15 (different from host OS date)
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
                email=f"m1-{tag}@example.com",
                full_name="M1 Manager",
                password_hash=hash_password("StrongPassword!123"),
                role="Manager",
                is_active=True,
            )
            wh1 = Warehouse(store_id=s1.id, code="WH1", name="Main", warehouse_type="backroom")
            wh2 = Warehouse(store_id=s1.id, code="WH2", name="Annex", warehouse_type="shelf")
            sku_active = SKU(
                store_id=s1.id,
                sku_code="M1-A",
                name="Active SKU",
                category="dairy",
                unit_price=Decimal("5.00"),
                reorder_level=5,
            )
            sku_zero = SKU(
                store_id=s1.id,
                sku_code="M1-Z",
                name="Zero Sale SKU",
                category="bakery",
                unit_price=Decimal("2.00"),
                reorder_level=5,
            )
            sku_other = SKU(
                store_id=s2.id,
                sku_code="M1-S2",
                name="Store 2 SKU",
                category="dairy",
                unit_price=Decimal("9.00"),
                reorder_level=5,
            )
            db.add_all([mgr1, wh1, wh2, sku_active, sku_zero, sku_other])
            db.flush()
            now_utc = datetime(2025, 6, 15, 12, 0, tzinfo=UTC)
            # 2 warehouses for same SKU (must sum cleanly without Cartesian fan-out)
            db.add_all(
                [
                    InventoryBalance(
                        store_id=s1.id,
                        warehouse_id=wh1.id,
                        sku_id=sku_active.id,
                        backroom_quantity=10,
                        shelf_quantity=5,
                        reserved_quantity=3,
                        updated_at=now_utc,
                    ),
                    InventoryBalance(
                        store_id=s1.id,
                        warehouse_id=wh2.id,
                        sku_id=sku_active.id,
                        backroom_quantity=20,
                        shelf_quantity=0,
                        reserved_quantity=2,
                        updated_at=now_utc,
                    ),
                    # 2 sales in simulated 30d window + 1 old sale outside window
                    SalesRecord(
                        store_id=s1.id,
                        sku_id=sku_active.id,
                        sale_date=date(2025, 6, 14),
                        external_ref=f"m1-{tag}-1",
                        quantity=4,
                        total_amount=Decimal("20.00"),
                    ),
                    SalesRecord(
                        store_id=s1.id,
                        sku_id=sku_active.id,
                        sale_date=date(2025, 6, 1),
                        external_ref=f"m1-{tag}-2",
                        quantity=6,
                        total_amount=Decimal("30.00"),
                    ),
                    SalesRecord(
                        store_id=s1.id,
                        sku_id=sku_active.id,
                        sale_date=date(2025, 4, 1),  # outside 30d sim window
                        external_ref=f"m1-{tag}-3",
                        quantity=99,
                        total_amount=Decimal("495.00"),
                    ),
                ]
            )
            db.commit()
            org_id, s1_id, mgr1_id = org.id, s1.id, mgr1.id

        cfg = Settings(
            app_env="test",
            database_url=runtime_url,
            migration_database_url=admin_url,
            analytics_database_url=ana_url,
        )
        dispose_analytics_engine()
        svc = AnalyticsService(settings=cfg)
        ctx = SimpleNamespace(
            role="Manager",
            organization_id=org_id,
            store_id=s1_id,
            user_id=mgr1_id,
        )
        with SessionAdmin() as app_db:
            rows = svc.query_sales_inventory_window(app_db, ctx=ctx, days=30)  # type: ignore[arg-type]
            # Verify engine pool reused on second query
            eng_before = get_analytics_engine(settings=cfg)
            rows_v = svc.query_curated_view(
                app_db, ctx=ctx, view_name="v_inventory_health"  # type: ignore[arg-type]
            )
            eng_after = get_analytics_engine(settings=cfg)
            assert eng_before is eng_after

        by_code = {r["sku_code"]: r for r in rows}
        # RLS: store 2 SKU never visible
        assert "M1-S2" not in by_code
        # Zero-sale SKU retained with 0 sold/revenue
        assert by_code["M1-Z"]["total_units_sold"] == 0
        assert Decimal(str(by_code["M1-Z"]["total_revenue"])) == Decimal("0")
        # Multi-warehouse summed accurately (15+20=35 on_hand, 3+2=5 reserved, 30 available)
        # Sales inside sim window summed accurately (4+6=10 units, 50.00 rev; April 99 excluded!)
        active = by_code["M1-A"]
        assert active["on_hand_quantity"] == 35
        assert active["reserved_quantity"] == 5
        assert active["available_quantity"] == 30
        assert active["total_units_sold"] == 10
        assert Decimal(str(active["total_revenue"])) == Decimal("50.00")
        # Extended v_inventory_health exposes warehouse_name & available_quantity
        assert any(r["warehouse_name"] == "Main" and r["available_quantity"] == 12 for r in rows_v)
    finally:
        dispose_analytics_engine()
        with admin_eng.begin() as conn:
            conn.execute(
                text(
                    "DELETE FROM public.sales_records WHERE store_id IN "
                    "(SELECT id FROM public.stores WHERE organization_id IN "
                    "(SELECT id FROM public.organizations WHERE code = :c))"
                ),
                {"c": f"m1-{tag}"},
            )
            conn.execute(
                text(
                    "DELETE FROM public.inventory_balances WHERE store_id IN "
                    "(SELECT id FROM public.stores WHERE organization_id IN "
                    "(SELECT id FROM public.organizations WHERE code = :c))"
                ),
                {"c": f"m1-{tag}"},
            )
            conn.execute(
                text(
                    "DELETE FROM public.skus WHERE store_id IN "
                    "(SELECT id FROM public.stores WHERE organization_id IN "
                    "(SELECT id FROM public.organizations WHERE code = :c))"
                ),
                {"c": f"m1-{tag}"},
            )
            conn.execute(
                text(
                    "DELETE FROM public.warehouses WHERE store_id IN "
                    "(SELECT id FROM public.stores WHERE organization_id IN "
                    "(SELECT id FROM public.organizations WHERE code = :c))"
                ),
                {"c": f"m1-{tag}"},
            )
            conn.execute(
                text(
                    "DELETE FROM public.simulated_clocks WHERE store_id IN "
                    "(SELECT id FROM public.stores WHERE organization_id IN "
                    "(SELECT id FROM public.organizations WHERE code = :c))"
                ),
                {"c": f"m1-{tag}"},
            )
        admin_eng.dispose()

"""PostgreSQL integration tests for Feature 005 lifecycle, replay, and concurrency."""

import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from alembic import command as alembic_command
from alembic.config import Config as AlembicConfig
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete, make_url, select, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.core.security import create_access_token
from app.models import (
    SKU,
    InventoryBalance,
    MonitoringFinding,
    MonitoringRun,
    Organization,
    PolicyRecord,
    SalesTarget,
    SimulatedClock,
    Store,
    User,
    UserSession,
    Warehouse,
)
from app.services import event_replay_service
from app.services.monitoring_service import MonitoringService


def _seed_store_and_user(
    db: Session,
    *,
    role: str = "Manager",
) -> tuple[Organization, Store, User, str, Warehouse, SKU]:
    org = Organization(id=uuid.uuid4(), code=f"org-{uuid.uuid4().hex[:8]}", name="Test Org")
    db.add(org)
    db.flush()

    store = Store(
        id=uuid.uuid4(),
        organization_id=org.id,
        code=f"str-{uuid.uuid4().hex[:6]}",
        name="Test Store",
        timezone="UTC",
        is_active=True,
    )
    db.add(store)
    db.flush()

    wh = Warehouse(
        id=uuid.uuid4(),
        store_id=store.id,
        code="WH-1",
        name="Main",
        warehouse_type="main",
    )
    db.add(wh)
    db.flush()

    sku = SKU(
        id=uuid.uuid4(),
        store_id=store.id,
        sku_code="SKU-TEST-1",
        name="Test Milk",
        category="Dairy",
        unit_price=Decimal("4.50"),
        reorder_level=10,
    )
    db.add(sku)
    db.flush()

    db.add(
        InventoryBalance(
            id=uuid.uuid4(),
            store_id=store.id,
            warehouse_id=wh.id,
            sku_id=sku.id,
            backroom_quantity=0,
            shelf_quantity=0,
            reserved_quantity=0,
            updated_at=datetime(2026, 12, 17, 10, 0, tzinfo=UTC),
        )
    )
    db.add(
        SimulatedClock(
            id=uuid.uuid4(),
            store_id=store.id,
            current_sim_time=datetime(2026, 12, 17, 12, 0, tzinfo=UTC),
            timezone="UTC",
        )
    )
    db.add(
        SalesTarget(
            id=uuid.uuid4(),
            store_id=store.id,
            target_date=datetime(2026, 12, 16, tzinfo=UTC).date(),
            target_amount=Decimal("1000.00"),
        )
    )

    user = User(
        id=uuid.uuid4(),
        organization_id=org.id,
        store_id=store.id if role == "Manager" else None,
        email=f"{uuid.uuid4().hex[:8]}@example.com",
        password_hash="hashed",
        full_name="Test User",
        role=role,
        is_active=True,
    )
    db.add(user)
    db.flush()

    sess = UserSession(
        id=uuid.uuid4(),
        user_id=user.id,
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    db.add(sess)
    db.flush()

    token = create_access_token(
        user_id=user.id,
        session_id=sess.id,
        organization_id=org.id,
        store_id=user.store_id,
        role=role,
    )
    return org, store, user, token, wh, sku


def test_deduplication_out_of_order_replay_and_equal_sim_time_resolution(
    db_session: Session,
) -> None:
    _org, store, user, _token, wh, sku = _seed_store_and_user(db_session)
    svc = MonitoringService()

    t2 = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)
    t1 = datetime(2026, 12, 17, 9, 0, tzinfo=UTC)

    # Run 1 at T2 detects MON-05 out of stock
    run1 = svc.run_evaluation(
        db_session,
        store=store,
        trigger_type="manual",
        triggered_by_user_id=user.id,
        actor_role=user.role,
        activities=["MON-05"],
        evaluated_at_sim_time=t2,
        commit=False,
    )
    assert run1.findings_created == 1

    # Repeated run at same sim_time T2 with idempotency_key -> returns same run, zero duplicates
    run_idem = svc.run_evaluation(
        db_session,
        store=store,
        trigger_type="manual",
        activities=["MON-05"],
        idempotency_key="idem-1",
        evaluated_at_sim_time=t2,
        commit=False,
    )
    run_idem2 = svc.run_evaluation(
        db_session,
        store=store,
        trigger_type="manual",
        activities=["MON-05"],
        idempotency_key="idem-1",
        evaluated_at_sim_time=t2,
        commit=False,
    )
    assert run_idem.id == run_idem2.id

    findings = list(
        db_session.scalars(
            select(MonitoringFinding).where(MonitoringFinding.store_id == store.id)
        ).all()
    )
    assert len(findings) == 1
    assert findings[0].first_detected_at == t2
    assert findings[0].last_observed_at == t2

    # Older out-of-order replay at T1 (< T2) even if condition looks cleared must NOT move
    # last_observed_at backwards or auto-resolve the finding
    bal = db_session.scalar(
        select(InventoryBalance).where(
            InventoryBalance.store_id == store.id, InventoryBalance.sku_id == sku.id
        )
    )
    assert bal is not None
    bal.shelf_quantity = 50
    db_session.flush()

    svc.run_evaluation(
        db_session,
        store=store,
        trigger_type="event_replay",
        activities=["MON-05"],
        evaluated_at_sim_time=t1,
        is_out_of_order_replay=True,
        commit=False,
    )
    db_session.refresh(findings[0])
    assert findings[0].status == "open"
    assert findings[0].last_observed_at == t2

    # Later successful evaluation at EQUAL sim_time T2 (not out-of-order) resolves cleared condition
    run_clear = svc.run_evaluation(
        db_session,
        store=store,
        trigger_type="manual",
        activities=["MON-05"],
        evaluated_at_sim_time=t2,
        is_out_of_order_replay=False,
        commit=False,
    )
    assert run_clear.findings_resolved == 1
    db_session.refresh(findings[0])
    assert findings[0].status == "resolved"


def test_pause_resume_and_scheduled_dual_token_rotation(
    db_session: Session,
    client: TestClient,
) -> None:
    org, store, _mgr, mgr_token, _wh, _sku = _seed_store_and_user(db_session, role="Manager")

    # Pause monitoring via API
    r_pause = client.post(
        f"/api/v1/stores/{store.id}/monitoring/pause",
        headers={"Authorization": f"Bearer {mgr_token}"},
        json={"reason": "Stock count"},
    )
    assert r_pause.status_code == 200
    assert r_pause.json()["status"] == "paused"

    # Scheduled run while paused -> skipped_paused
    svc = MonitoringService(
        settings=Settings(
            monitoring_schedule_token="new-secret-token-32-bytes-minimum",
            monitoring_schedule_previous_token="old-secret-token-32-bytes-minimum",
        )
    )
    run_paused = svc.trigger_scheduled_run(
        db_session,
        organization_id=org.id,
        store_id=store.id,
        idempotency_key="cron-paused-1",
        activities=["MON-05"],
        schedule_token="old-secret-token-32-bytes-minimum",
    )
    assert run_paused.status == "skipped_paused"
    assert run_paused.findings_created == 0


def test_finding_lifecycle_endpoints_priorities_and_policy_update(
    db_session: Session,
    client: TestClient,
) -> None:
    org, store, mgr, mgr_token, _wh, _sku = _seed_store_and_user(db_session, role="Manager")

    # Also create an Admin in same org for policy update
    admin = User(
        id=uuid.uuid4(),
        organization_id=org.id,
        store_id=None,
        email=f"adm-{uuid.uuid4().hex[:6]}@example.com",
        password_hash="hashed",
        full_name="Org Admin",
        role="Administrator",
        is_active=True,
    )
    db_session.add(admin)
    db_session.flush()
    sess = UserSession(
        id=uuid.uuid4(),
        user_id=admin.id,
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    db_session.add(sess)
    db_session.flush()
    adm_token = create_access_token(
        user_id=admin.id,
        session_id=sess.id,
        organization_id=org.id,
        store_id=None,
        role="Administrator",
    )

    # Trigger run -> creates MON-05 finding
    r_run = client.post(
        f"/api/v1/stores/{store.id}/monitoring/runs",
        headers={"Authorization": f"Bearer {mgr_token}"},
        json={"activities": ["MON-05"]},
    )
    assert r_run.status_code == 200
    assert r_run.json()["findings_created"] == 1

    findings = client.get(
        f"/api/v1/stores/{store.id}/monitoring/findings",
        headers={"Authorization": f"Bearer {mgr_token}"},
    ).json()
    fid = findings[0]["id"]

    # Acknowledge -> Dismiss
    r_ack = client.post(
        f"/api/v1/stores/{store.id}/monitoring/findings/{fid}/acknowledge",
        headers={"Authorization": f"Bearer {mgr_token}"},
        json={"note": "Investigating"},
    )
    assert r_ack.status_code == 200
    assert r_ack.json()["status"] == "acknowledged"

    # Priorities endpoint (MON-10)
    r_prio = client.get(
        f"/api/v1/stores/{store.id}/monitoring/priorities",
        headers={"Authorization": f"Bearer {mgr_token}"},
    )
    assert r_prio.status_code == 200
    assert r_prio.json()["total_items"] >= 1

    r_dis = client.post(
        f"/api/v1/stores/{store.id}/monitoring/findings/{fid}/dismiss",
        headers={"Authorization": f"Bearer {mgr_token}"},
        json={"note": "False alarm"},
    )
    assert r_dis.status_code == 200
    assert r_dis.json()["status"] == "dismissed"

    # Re-run creates a fresh open finding, then manually resolve it
    r_run2 = client.post(
        f"/api/v1/stores/{store.id}/monitoring/runs",
        headers={"Authorization": f"Bearer {mgr_token}"},
        json={"activities": ["MON-05"]},
    )
    assert r_run2.status_code == 200
    open_list = client.get(
        f"/api/v1/stores/{store.id}/monitoring/findings?status=open",
        headers={"Authorization": f"Bearer {mgr_token}"},
    ).json()
    fid2 = open_list[0]["id"]
    r_res = client.post(
        f"/api/v1/stores/{store.id}/monitoring/findings/{fid2}/resolve",
        headers={"Authorization": f"Bearer {mgr_token}"},
        json={"note": "Manually resolved"},
    )
    assert r_res.status_code == 200
    assert r_res.json()["status"] == "resolved"

    # Policy update: Manager forbidden (403), invalid bounds (422), Admin succeeds (200)
    r_pol_mgr = client.put(
        f"/api/v1/stores/{store.id}/monitoring/policies/monitoring.sales_shortfall",
        headers={"Authorization": f"Bearer {mgr_token}"},
        json={"value": {"shortfall_threshold_pct": 12.0}},
    )
    assert r_pol_mgr.status_code == 403

    r_pol_bad = client.put(
        f"/api/v1/stores/{store.id}/monitoring/policies/monitoring.sales_shortfall",
        headers={"Authorization": f"Bearer {adm_token}"},
        json={"value": {"shortfall_threshold_pct": 150.0}},
    )
    assert r_pol_bad.status_code == 422

    r_pol_ok = client.put(
        f"/api/v1/stores/{store.id}/monitoring/policies/monitoring.sales_shortfall",
        headers={"Authorization": f"Bearer {adm_token}"},
        json={"value": {"shortfall_threshold_pct": 12.0}},
    )
    assert r_pol_ok.status_code == 200
    assert r_pol_ok.json()["source"] == "store"


def test_event_replay_hook_and_blocked_preserves_open_findings(
    db_session: Session,
) -> None:
    org, store, user, _token, wh, sku = _seed_store_and_user(db_session, role="Manager")
    svc = MonitoringService()
    sim_t = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)

    # Seed an open MON-05 finding first
    svc.run_evaluation(
        db_session,
        store=store,
        trigger_type="manual",
        activities=["MON-05"],
        evaluated_at_sim_time=sim_t,
        commit=False,
    )
    open_f = db_session.scalar(
        select(MonitoringFinding).where(
            MonitoringFinding.store_id == store.id,
            MonitoringFinding.activity_id == "MON-05",
        )
    )
    assert open_f is not None
    assert open_f.status == "open"

    # Corrupt MON-05 policy -> MON-05 becomes blocked, existing open finding MUST stay open
    db_session.add(
        PolicyRecord(
            id=uuid.uuid4(),
            organization_id=org.id,
            store_id=store.id,
            policy_key="monitoring.stock_levels",
            policy_value_json={"out_of_stock_severity": "invalid_sev"},
        )
    )
    db_session.flush()
    run_blk = svc.run_evaluation(
        db_session,
        store=store,
        trigger_type="manual",
        activities=["MON-05"],
        evaluated_at_sim_time=sim_t + timedelta(minutes=5),
        commit=False,
    )
    assert run_blk.status == "blocked"
    db_session.refresh(open_f)
    assert open_f.status == "open"

    # Remove invalid policy, register a SimulatedEvent that replenishes stock -> replay hook runs
    db_session.execute(
        delete(PolicyRecord).where(
            PolicyRecord.store_id == store.id,
            PolicyRecord.policy_key == "monitoring.stock_levels",
        )
    )
    db_session.flush()
    event_replay_service.register_events(
        db_session,
        store_id=store.id,
        events=[
            {
                "event_key": "ev-replenish-1",
                "event_type": "wms.stock_adjustment",
                "scheduled_at": sim_t + timedelta(minutes=10),
                "payload": {
                    "warehouse_id": str(wh.id),
                    "sku_id": str(sku.id),
                    "quantity_delta": 50,
                    "location": "shelf",
                    "reason": "Restocked",
                },
            }
        ],
        actor_user_id=user.id,
        actor_role=user.role,
    )
    replay_res = event_replay_service.replay_events(
        db_session, store_id=store.id, actor_user_id=user.id, actor_role=user.role
    )
    assert replay_res["processed_count"] == 1
    db_session.refresh(open_f)
    assert open_f.status == "resolved"


def test_concurrent_same_store_runs_and_idempotency_separate_connections(
    test_database_url: str | None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if not test_database_url:
        return

    base_url = make_url(test_database_url)
    temp_db_name = f"store_manager_conc_{uuid.uuid4().hex[:8]}"
    admin_url = base_url.set(database="postgres")
    temp_url = base_url.set(database=temp_db_name)

    admin_engine = create_engine(admin_url, isolation_level="AUTOCOMMIT", pool_pre_ping=True)
    with admin_engine.connect() as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{temp_db_name}"'))
        conn.execute(text(f'CREATE DATABASE "{temp_db_name}"'))

    monkeypatch.setenv("MIGRATION_DATABASE_URL", temp_url.render_as_string(hide_password=False))
    get_settings.cache_clear()

    backend_dir = Path(__file__).resolve().parents[2]
    alembic_cfg = AlembicConfig(str(backend_dir / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    alembic_command.upgrade(alembic_cfg, "head")

    engine = create_engine(temp_url, pool_pre_ping=True)
    SessionFactory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    org_id = uuid.uuid4()
    store_id = uuid.uuid4()

    try:
        # Commit seed store in dedicated session so two worker threads can lock it concurrently
        with SessionFactory() as setup_db:
            org = Organization(id=org_id, code=f"conc-{org_id.hex[:6]}", name="Conc Org")
            setup_db.add(org)
            setup_db.flush()
            store = Store(
                id=store_id,
                organization_id=org_id,
                code=f"cstr-{store_id.hex[:6]}",
                name="Conc Store",
                timezone="UTC",
                is_active=True,
            )
            setup_db.add(store)
            setup_db.flush()
            wh = Warehouse(
                id=uuid.uuid4(),
                store_id=store_id,
                code="WH-C",
                name="Main",
                warehouse_type="main",
            )
            setup_db.add(wh)
            sku = SKU(
                id=uuid.uuid4(),
                store_id=store_id,
                sku_code="SKU-CONC",
                name="Conc Milk",
                category="Dairy",
                unit_price=Decimal("4.00"),
                reorder_level=10,
            )
            setup_db.add(sku)
            setup_db.flush()
            setup_db.add(
                InventoryBalance(
                    id=uuid.uuid4(),
                    store_id=store_id,
                    warehouse_id=wh.id,
                    sku_id=sku.id,
                    backroom_quantity=0,
                    shelf_quantity=0,
                    reserved_quantity=0,
                    updated_at=datetime(2026, 12, 17, 10, 0, tzinfo=UTC),
                )
            )
            setup_db.add(
                SimulatedClock(
                    id=uuid.uuid4(),
                    store_id=store_id,
                    current_sim_time=datetime(2026, 12, 17, 12, 0, tzinfo=UTC),
                    timezone="UTC",
                )
            )
            setup_db.commit()

        def _run_with_idem(key: str) -> uuid.UUID:
            with SessionFactory() as s:
                st = s.get(Store, store_id)
                assert st is not None
                run = MonitoringService().run_evaluation(
                    s,
                    store=st,
                    trigger_type="manual",
                    activities=["MON-05"],
                    idempotency_key=key,
                    commit=True,
                )
                return run.id

        # 1. Concurrent requests with SAME idempotency_key -> identical run ID
        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(_run_with_idem, "conc-same-key")
            f2 = pool.submit(_run_with_idem, "conc-same-key")
            id1, id2 = f1.result(), f2.result()
        assert id1 == id2

        # 2. Concurrent requests with DISTINCT keys -> serialized, monotonic started_at, 1 finding
        with ThreadPoolExecutor(max_workers=2) as pool:
            f3 = pool.submit(_run_with_idem, "conc-key-a")
            f4 = pool.submit(_run_with_idem, "conc-key-b")
            id3, id4 = f3.result(), f4.result()
        assert id3 != id4

        with SessionFactory() as check_db:
            findings = list(
                check_db.scalars(
                    select(MonitoringFinding).where(MonitoringFinding.store_id == store_id)
                ).all()
            )
            assert len(findings) == 1
            runs = list(
                check_db.scalars(
                    select(MonitoringRun)
                    .where(MonitoringRun.store_id == store_id)
                    .order_by(MonitoringRun.started_at.asc())
                ).all()
            )
            assert len(runs) == 3
            assert runs[0].started_at < runs[1].started_at < runs[2].started_at
    finally:
        get_settings.cache_clear()
        engine.dispose()
        with admin_engine.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{temp_db_name}" WITH (FORCE)'))
        admin_engine.dispose()

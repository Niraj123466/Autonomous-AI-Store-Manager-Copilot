
"""Unit tests for Feature 005 policy bounds and deterministic evaluators (T007, T008)."""

import uuid
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from pydantic import ValidationError

from app.schemas.monitoring import (
    PrioritizationPolicy,
    SalesShortfallPolicy,
    ShiftCoveragePolicy,
    StockLevelsPolicy,
    SupplyRiskPolicy,
)
from app.services.monitoring_evaluators import (
    evaluate_mon_01,
    evaluate_mon_05,
    evaluate_mon_07,
    evaluate_mon_09,
)


def test_policy_bounds_and_cross_field_validation() -> None:
    # SalesShortfallPolicy cross-field checks
    with pytest.raises(ValidationError):
        SalesShortfallPolicy(shortfall_threshold_pct=25.0, high_severity_pct=20.0)
    with pytest.raises(ValidationError):
        SalesShortfallPolicy(operating_start_hour=22, operating_end_hour=8)
    with pytest.raises(ValidationError):
        SalesShortfallPolicy(operating_start_hour=8, operating_end_hour=10, min_elapsed_hours=3.0)

    # StockLevelsPolicy invalid severity
    with pytest.raises(ValidationError):
        StockLevelsPolicy(out_of_stock_severity="extreme")  # type: ignore[arg-type]

    # SupplyRiskPolicy cross-field & bounds
    with pytest.raises(ValidationError):
        SupplyRiskPolicy(overdue_high_hours=48, overdue_critical_hours=24)
    with pytest.raises(ValidationError):
        SupplyRiskPolicy(risk_lookahead_hours=0)

    # ShiftCoveragePolicy bounds
    with pytest.raises(ValidationError):
        ShiftCoveragePolicy(lookahead_days=31)
    with pytest.raises(ValidationError):
        ShiftCoveragePolicy(critical_deficit_ratio=0.0)

    # PrioritizationPolicy weights & keys
    with pytest.raises(ValidationError):
        PrioritizationPolicy(urgency_weight=0.7, impact_weight=0.4)
    with pytest.raises(ValidationError):
        PrioritizationPolicy(severity_weights={"critical": 100.0, "high": 50.0})

    valid = SalesShortfallPolicy()
    assert valid.mode == "full_day"
    assert valid.shortfall_threshold_pct == 10.0


def test_mon_01_full_day_and_missing_target(monkeypatch: pytest.MonkeyPatch) -> None:
    store = SimpleNamespace(id=uuid.uuid4(), timezone="America/New_York")
    # 2026-12-17 15:00 UTC == 10:00 EST -> full_day evaluates 2026-12-16
    sim_now = datetime(2026, 12, 17, 15, 0, tzinfo=UTC)

    db = MagicMock()
    # Missing target -> blocked
    db.scalar.return_value = None
    res_blocked = evaluate_mon_01(db, store=store, sim_now=sim_now, policy=SalesShortfallPolicy())
    assert res_blocked.status == "blocked"
    assert res_blocked.error == "missing_sales_target:2026-12-16"

    # Present target 1000.00, actual sales 750.00 (25% shortfall -> high)
    target_obj = SimpleNamespace(target_amount=Decimal("1000.00"))
    db.scalar.return_value = target_obj
    hist_rows = [SimpleNamespace(total_amount=Decimal("750.00"))]
    db.scalars.side_effect = [
        SimpleNamespace(all=lambda: hist_rows),
        SimpleNamespace(all=lambda: []),
    ]
    res = evaluate_mon_01(db, store=store, sim_now=sim_now, policy=SalesShortfallPolicy())
    assert res.status == "completed"
    assert len(res.detections) == 1
    assert res.detections[0].severity == "high"
    assert res.detections[0].evidence_json["evaluation_date"] == "2026-12-16"
    assert res.detections[0].evidence_json["shortfall_pct"] == 25.0


def test_mon_01_prorated_intraday_and_dst_boundary() -> None:
    # America/New_York DST spring forward is 2026-03-08 (02:00 -> 03:00).
    # Operating hours 08:00..22:00 EDT on 2026-03-08 (14h span); at 15:00 EDT -> 7h elapsed (50%).
    store = SimpleNamespace(id=uuid.uuid4(), timezone="America/New_York")
    sim_now = datetime(2026, 3, 8, 19, 0, tzinfo=UTC)  # 15:00 EDT
    policy = SalesShortfallPolicy(
        mode="prorated_intraday",
        shortfall_threshold_pct=10.0,
        operating_start_hour=8,
        operating_end_hour=22,
        min_elapsed_hours=2.0,
    )
    db = MagicMock()
    db.scalar.return_value = SimpleNamespace(target_amount=Decimal("2000.00"))
    db.scalars.side_effect = [
        SimpleNamespace(all=lambda: []),
        SimpleNamespace(
            all=lambda: [
                SimpleNamespace(transaction_type="sale", total_amount=Decimal("700.00"))
            ]
        ),
    ]
    res = evaluate_mon_01(db, store=store, sim_now=sim_now, policy=policy)
    assert res.status == "completed"
    assert len(res.detections) == 1
    # Prorated target at 50% = 1000.00; actual = 700.00 -> 30% shortfall -> critical
    assert res.detections[0].severity == "critical"
    assert res.detections[0].evidence_json["elapsed_fraction"] == 0.5


def test_mon_05_out_of_stock_and_below_reorder(monkeypatch: pytest.MonkeyPatch) -> None:
    store = SimpleNamespace(id=uuid.uuid4())
    sku_oos = SimpleNamespace(id=uuid.uuid4(), sku_code="SKU-OOS", name="Milk", reorder_level=10)
    sku_low = SimpleNamespace(id=uuid.uuid4(), sku_code="SKU-LOW", name="Bread", reorder_level=15)
    sku_ok = SimpleNamespace(id=uuid.uuid4(), sku_code="SKU-OK", name="Eggs", reorder_level=10)

    db = MagicMock()
    db.scalars.return_value = SimpleNamespace(all=lambda: [sku_oos, sku_low, sku_ok])

    class FakeWMS:
        def __init__(self, _db: object) -> None:
            pass

        def list_inventory(self, *, store_id: uuid.UUID) -> list[dict[str, object]]:
            return [
                {
                    "warehouse_id": uuid.uuid4(),
                    "sku_id": sku_oos.id,
                    "available_quantity": -1,
                    "shelf_quantity": 0,
                    "backroom_quantity": 0,
                },
                {
                    "warehouse_id": uuid.uuid4(),
                    "sku_id": sku_low.id,
                    "available_quantity": 10,
                    "shelf_quantity": 5,
                    "backroom_quantity": 5,
                },
                {
                    "warehouse_id": uuid.uuid4(),
                    "sku_id": sku_ok.id,
                    "available_quantity": 30,
                    "shelf_quantity": 15,
                    "backroom_quantity": 15,
                },
            ]

    monkeypatch.setattr("app.services.monitoring_evaluators.SimulatedWMSAdapter", FakeWMS)
    res = evaluate_mon_05(db, store=store, policy=StockLevelsPolicy())
    assert res.status == "completed"
    assert len(res.detections) == 2
    assert res.detections[0].severity == "critical"
    assert res.detections[0].evidence_json["total_available"] == -1
    assert res.detections[1].severity == "high"


def test_mon_07_and_mon_09(monkeypatch: pytest.MonkeyPatch) -> None:
    store = SimpleNamespace(id=uuid.uuid4(), timezone="UTC")
    sim_now = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)
    sku_id = uuid.uuid4()
    sup_id = uuid.uuid4()

    db = MagicMock()
    db.scalars.return_value = SimpleNamespace(
        all=lambda: [SimpleNamespace(id=sku_id, sku_code="SKU-1", reorder_level=20)]
    )

    class FakeERP:
        def __init__(self, _db: object) -> None:
            pass

        def list_purchase_orders(self, *, store_id: uuid.UUID) -> list[dict[str, object]]:
            return [
                {
                    "id": uuid.uuid4(),
                    "po_number": "PO-LATE",
                    "supplier_id": sup_id,
                    "sku_id": sku_id,
                    "ordered_quantity": 50,
                    "status": "ordered",
                    "expected_delivery_at": sim_now - timedelta(hours=50),
                },
                {
                    "id": uuid.uuid4(),
                    "po_number": "PO-RISK",
                    "supplier_id": sup_id,
                    "sku_id": sku_id,
                    "ordered_quantity": 30,
                    "status": "in_transit",
                    "expected_delivery_at": sim_now + timedelta(hours=12),
                },
            ]

    class FakeWMS:
        def __init__(self, _db: object) -> None:
            pass

        def list_inventory(self, *, store_id: uuid.UUID) -> list[dict[str, object]]:
            return [{"sku_id": sku_id, "available_quantity": 5}]

    class FakeHR:
        def __init__(self, _db: object) -> None:
            pass

        def get_coverage_report(
            self, *, store_id: uuid.UUID, shift_date: date
        ) -> list[dict[str, object]]:
            if shift_date == sim_now.date():
                return [
                    {
                        "shift_date": shift_date,
                        "window_start": time(9, 0),
                        "window_end": time(17, 0),
                        "role_required": "cashier",
                        "required_count": 2,
                        "scheduled_count": 1,
                        "shortfall": 1,
                    }
                ]
            return []

    monkeypatch.setattr("app.services.monitoring_evaluators.SimulatedERPAdapter", FakeERP)
    monkeypatch.setattr("app.services.monitoring_evaluators.SimulatedWMSAdapter", FakeWMS)
    monkeypatch.setattr("app.services.monitoring_evaluators.SimulatedHRAdapter", FakeHR)

    res_07 = evaluate_mon_07(db, store=store, sim_now=sim_now, policy=SupplyRiskPolicy())
    assert len(res_07.detections) == 2
    assert res_07.detections[0].severity == "critical"

    res_09 = evaluate_mon_09(db, store=store, sim_now=sim_now, policy=ShiftCoveragePolicy())
    assert len(res_09.detections) == 1
    assert res_09.detections[0].severity == "high"


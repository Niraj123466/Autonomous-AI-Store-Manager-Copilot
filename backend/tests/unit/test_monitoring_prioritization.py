"""Unit tests for MON-10 deterministic prioritization engine (T012)."""

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.schemas.monitoring import PrioritizationPolicy
from app.services.monitoring_prioritization import rank_unresolved_issues


def test_mon_10_deterministic_ranking_and_weight_sensitivity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store_id = uuid.uuid4()
    sim_now = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)

    f_crit = SimpleNamespace(
        id=uuid.UUID("00000000-0000-0000-0000-000000000001"),
        activity_id="MON-05",
        title="Out of stock SKU-1",
        severity="critical",
        status="open",
        first_detected_at=sim_now - timedelta(hours=2),
        dedup_key="MON-05:1",
        business_impact="Lost sales",
    )
    f_med = SimpleNamespace(
        id=uuid.UUID("00000000-0000-0000-0000-000000000002"),
        activity_id="MON-01",
        title="Sales shortfall",
        severity="medium",
        status="acknowledged",
        first_detected_at=sim_now - timedelta(hours=1),
        dedup_key="MON-01:1",
        business_impact="Revenue gap",
    )

    repo = MagicMock()
    repo.list_findings.return_value = [f_med, f_crit]

    class FakeDesk:
        def __init__(self, _db: object) -> None:
            pass

        def list_tasks(self, *, store_id: uuid.UUID) -> list[dict[str, object]]:
            return [
                {
                    "id": uuid.UUID("00000000-0000-0000-0000-000000000010"),
                    "task_ref": "TSK-OVERDUE",
                    "title": "Overdue restock",
                    "priority": "high",
                    "status": "open",
                    "due_at": sim_now - timedelta(hours=10),
                    "escalation_level": 1,
                },
                {
                    "id": uuid.UUID("00000000-0000-0000-0000-000000000011"),
                    "task_ref": "TSK-FUTURE",
                    "title": "Not overdue",
                    "priority": "critical",
                    "status": "open",
                    "due_at": sim_now + timedelta(hours=5),
                    "escalation_level": 0,
                },
            ]

        def list_tickets(self, *, store_id: uuid.UUID) -> list[dict[str, object]]:
            return [
                {
                    "id": uuid.UUID("00000000-0000-0000-0000-000000000020"),
                    "ticket_ref": "TCK-ESC",
                    "title": "Escalated complaint",
                    "priority": "medium",
                    "status": "escalated",
                    "assigned_queue": "cs",
                    "sla_due_at": sim_now + timedelta(hours=2),
                },
                {
                    "id": uuid.UUID("00000000-0000-0000-0000-000000000021"),
                    "ticket_ref": "TCK-CLOSED",
                    "title": "Closed ticket",
                    "priority": "critical",
                    "status": "closed",
                    "assigned_queue": "cs",
                    "sla_due_at": sim_now - timedelta(hours=5),
                },
            ]

    monkeypatch.setattr(
        "app.services.monitoring_prioritization.SimulatedTaskServiceDeskAdapter", FakeDesk
    )

    db = MagicMock()
    res1 = rank_unresolved_issues(
        db,
        store_id=store_id,
        sim_now=sim_now,
        policy=PrioritizationPolicy(),
        repository=repo,
    )
    res2 = rank_unresolved_issues(
        db,
        store_id=store_id,
        sim_now=sim_now,
        policy=PrioritizationPolicy(),
        repository=repo,
    )

    # Reproducible deterministic ordering; TSK-FUTURE and TCK-CLOSED excluded
    assert [i.source_id for i in res1.items] == [i.source_id for i in res2.items]
    assert res1.total_items == 4
    assert res1.items[0].source_type == "monitoring_finding"
    assert res1.items[0].rank == 1
    assert any(i.source_type == "operational_task" for i in res1.items)
    assert any(i.source_type == "service_ticket" for i in res1.items)
    assert all(i.title != "Not overdue" and i.title != "Closed ticket" for i in res1.items)

    # Weight change updates scores deterministically
    res_urgency_heavy = rank_unresolved_issues(
        db,
        store_id=store_id,
        sim_now=sim_now,
        policy=PrioritizationPolicy(urgency_weight=1.0, impact_weight=0.0),
        repository=repo,
    )
    assert (
        res_urgency_heavy.items[0].composite_priority_score
        == res_urgency_heavy.items[0].urgency_score
    )


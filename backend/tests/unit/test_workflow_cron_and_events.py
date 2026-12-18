"""Unit tests for stdlib 5-field cron parser and event payload sanitization (Phase 3 C.4)."""

from datetime import UTC, datetime

import pytest

from app.services.workflow_cron import (
    CronExpressionError,
    next_cron_fire_time,
    validate_cron_expression,
)
from app.services.workflow_event_dispatcher import WorkflowEventDispatcher


def test_cron_validation_and_timezone_next_fire() -> None:
    validate_cron_expression("0 6 * * *")
    validate_cron_expression("*/15 8-18 * * 1-5")

    with pytest.raises(CronExpressionError):
        validate_cron_expression("0 6 * *")
    with pytest.raises(CronExpressionError):
        validate_cron_expression("65 6 * * *")
    with pytest.raises(CronExpressionError):
        validate_cron_expression("0 6 * * foo")

    # 06:00 America/New_York in winter (EST = UTC-5) -> 11:00 UTC
    after = datetime(2026, 1, 15, 10, 30, tzinfo=UTC)
    nxt = next_cron_fire_time("0 6 * * *", after=after, tz_name="America/New_York")
    assert nxt == datetime(2026, 1, 15, 11, 0, tzinfo=UTC)


def test_event_payload_sanitization_and_filter_matching() -> None:
    clean = WorkflowEventDispatcher._sanitize_payload(
        {
            "sku_id": "sku-1",
            "organization_id": "evil-org",
            "store_id": "evil-store",
            "actor_role": "Administrator",
            "severity": "high",
        }
    )
    assert clean == {"sku_id": "sku-1", "severity": "high"}
    assert WorkflowEventDispatcher._matches_filter({"severity": "high"}, clean) is True
    assert WorkflowEventDispatcher._matches_filter({"severity": "low"}, clean) is False


"""Deterministic analytics summary stats and composite-plan validation helpers."""

from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from app.schemas.analytics_plan import MAX_COMPOSITE_SUB_PLANS, AnalyticsCompositePlan
from app.services.analytics_query_validator import (
    DEFAULT_MIN_GROUP_SIZE,
    AnalyticsPlanValidationError,
    ValidatedAnalyticsQuery,
    validate_analytics_query_plan,
)


def _to_decimal(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, Decimal):
        return value
    if isinstance(value, (int, float)):
        return Decimal(str(value))
    if isinstance(value, str):
        try:
            return Decimal(value)
        except InvalidOperation:
            return None
    return None


def validate_composite_query_plan(
    composite: AnalyticsCompositePlan,
    *,
    actor_role: str,
    sim_today: date | None,
    app_env: str = "production",
    configured_min_group_size: int = DEFAULT_MIN_GROUP_SIZE,
) -> list[ValidatedAnalyticsQuery] | None:
    """Validate every sub-plan individually and enforce cross-query privacy boundaries.

    Returns None when composite.needs_clarification is True (zero SQL / DB access).
    Raises AnalyticsPlanValidationError if any sub-plan is invalid or if a multi-query
    composite mixes confidential aggregation_only datasets.
    """
    if composite.needs_clarification:
        return None
    if len(composite.sub_plans) > MAX_COMPOSITE_SUB_PLANS:
        raise AnalyticsPlanValidationError(
            f"Composite analytics supports at most {MAX_COMPOSITE_SUB_PLANS} sub-queries."
        )

    validated_list: list[ValidatedAnalyticsQuery] = []
    for sp in composite.sub_plans:
        vq = validate_analytics_query_plan(
            sp,
            actor_role=actor_role,
            sim_today=sim_today,
            app_env=app_env,
            configured_min_group_size=configured_min_group_size,
        )
        if vq is None:
            raise AnalyticsPlanValidationError(
                "Clarification sub-plan is not valid inside a composite query."
            )
        validated_list.append(vq)

    if len(validated_list) > 1 and any(vq.dataset.aggregation_only for vq in validated_list):
        raise AnalyticsPlanValidationError(
            "Confidential count-only datasets cannot be combined with other queries "
            "in a single composite analysis."
        )

    return validated_list


def compute_deterministic_summary(
    validated: ValidatedAnalyticsQuery,
    *,
    rows: list[dict[str, Any]],
    truncated: bool,
) -> dict[str, Any]:
    """Compute exact Decimal totals, drivers, and shares without relying on LLM math."""
    dims = list(validated.dimensions)
    metric_aliases = [m.alias for m in validated.metrics] + [
        c.alias for c in validated.calculated_metrics
    ]
    summary: dict[str, Any] = {
        "row_count": len(rows),
        "truncated": truncated,
        "totals_partial": truncated,
        "metrics": {},
    }
    if not rows or not metric_aliases:
        return summary

    def _label(row: dict[str, Any]) -> str | None:
        if not dims:
            return None
        return " | ".join("null" if row.get(d) is None else str(row.get(d)) for d in dims)

    for alias in metric_aliases:
        entries: list[tuple[str | None, Decimal]] = []
        null_count = 0
        for r in rows:
            dec = _to_decimal(r.get(alias))
            if dec is None:
                null_count += 1
            else:
                entries.append((_label(r), dec))

        if not entries:
            summary["metrics"][alias] = {
                "non_null_count": 0,
                "null_count": null_count,
                "sum": None,
                "min": None,
                "max": None,
            }
            continue

        total = sum((val for _, val in entries), Decimal("0"))
        min_lbl, min_val = min(entries, key=lambda pair: pair[1])
        max_lbl, max_val = max(entries, key=lambda pair: pair[1])

        metric_info: dict[str, Any] = {
            "non_null_count": len(entries),
            "null_count": null_count,
            "sum": str(total),
            "min": {"value": str(min_val), "group": min_lbl},
            "max": {"value": str(max_val), "group": max_lbl},
        }

        # Share-of-total only when non-truncated, multiple rows, and all values non-negative
        if (
            not truncated
            and len(entries) > 1
            and total > Decimal("0")
            and all(val >= Decimal("0") for _, val in entries)
        ):
            top_entries = sorted(entries, key=lambda pair: pair[1], reverse=True)[:3]
            metric_info["top_shares_pct"] = [
                {
                    "group": lbl,
                    "value": str(val),
                    "share_pct": str(((val / total) * Decimal("100")).quantize(Decimal("0.01"))),
                }
                for lbl, val in top_entries
            ]

        summary["metrics"][alias] = metric_info

    return summary


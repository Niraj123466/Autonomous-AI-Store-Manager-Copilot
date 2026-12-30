"""Deterministic validator for structured AnalyticsQueryPlan objects."""

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from app.schemas.analytics_plan import (
    AnalyticsCalculatedMetric,
    AnalyticsFilter,
    AnalyticsHavingFilter,
    AnalyticsMetric,
    AnalyticsOrderBy,
    AnalyticsQueryPlan,
    DateGrain,
    RelativePeriod,
)
from app.services.analytics_catalog import (
    ANALYTICS_DATASET_CATALOG,
    FORBIDDEN_SCOPE_FIELDS,
    SQL_RESERVED_ALIASES,
    DatasetSpec,
    FieldDataType,
)

MAX_IN_LIST_LENGTH = 50
MAX_ILIKE_PREFIX_LEN = 100
DEFAULT_MIN_GROUP_SIZE = 5


class AnalyticsPlanValidationError(ValueError):
    """Raised when a structured AnalyticsQueryPlan violates safety or catalog rules."""


@dataclass(frozen=True)
class ResolvedDateRange:
    """Server-resolved inclusive calendar date window."""

    date_field: str
    start_date: date
    end_date: date


@dataclass(frozen=True)
class ValidatedAnalyticsQuery:
    """Fully validated query plan ready for deterministic SQL compilation."""

    dataset: DatasetSpec
    dimensions: tuple[str, ...]
    date_grain: DateGrain | None
    metrics: tuple[AnalyticsMetric, ...]
    calculated_metrics: tuple[AnalyticsCalculatedMetric, ...]
    filters: tuple[AnalyticsFilter, ...]
    having: tuple[AnalyticsHavingFilter, ...]
    date_range: ResolvedDateRange | None
    comparison_range: ResolvedDateRange | None
    order_by: tuple[AnalyticsOrderBy, ...]
    limit: int
    min_group_size: int
    function_window: tuple[date, date] | None = None


def _is_strict_numeric(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _parse_iso_date(raw: str, *, field_name: str) -> date:
    try:
        return date.fromisoformat(raw)
    except ValueError as exc:
        raise AnalyticsPlanValidationError(f"Invalid calendar date for {field_name}.") from exc


def resolve_relative_period(period: RelativePeriod, *, sim_today: date) -> tuple[date, date]:
    """Resolve a relative period strictly against the simulated store date."""
    if period == "today":
        return sim_today, sim_today
    if period == "yesterday":
        y = sim_today - timedelta(days=1)
        return y, y
    if period == "this_week":
        week_start = sim_today - timedelta(days=sim_today.weekday())
        return week_start, sim_today
    if period == "last_week":
        this_monday = sim_today - timedelta(days=sim_today.weekday())
        prev_end = this_monday - timedelta(days=1)
        return prev_end - timedelta(days=6), prev_end
    if period == "last_7_days":
        return sim_today - timedelta(days=6), sim_today
    if period == "last_14_days":
        return sim_today - timedelta(days=13), sim_today
    if period == "last_30_days":
        return sim_today - timedelta(days=29), sim_today
    if period == "last_60_days":
        return sim_today - timedelta(days=59), sim_today
    if period == "last_90_days":
        return sim_today - timedelta(days=89), sim_today
    if period == "this_month":
        return sim_today.replace(day=1), sim_today
    if period == "last_month":
        end_prev = sim_today.replace(day=1) - timedelta(days=1)
        return end_prev.replace(day=1), end_prev
    if period == "this_quarter":
        q_month = ((sim_today.month - 1) // 3) * 3 + 1
        return date(sim_today.year, q_month, 1), sim_today
    if period == "last_quarter":
        cur_q_month = ((sim_today.month - 1) // 3) * 3 + 1
        end_prev_q = date(sim_today.year, cur_q_month, 1) - timedelta(days=1)
        prev_q_month = ((end_prev_q.month - 1) // 3) * 3 + 1
        return date(end_prev_q.year, prev_q_month, 1), end_prev_q
    if period == "this_year":
        return date(sim_today.year, 1, 1), sim_today
    if period == "last_year":
        prev_year = sim_today.year - 1
        return date(prev_year, 1, 1), date(prev_year, 12, 31)
    raise AnalyticsPlanValidationError(f"Unsupported relative period '{period}'.")


def _check_scalar_type(value: Any, data_type: FieldDataType, *, field_name: str) -> None:
    if data_type == "numeric":
        if not _is_strict_numeric(value):
            raise AnalyticsPlanValidationError(
                f"Filter on numeric field '{field_name}' requires a number."
            )
    elif data_type == "date":
        if not isinstance(value, str):
            raise AnalyticsPlanValidationError(
                f"Filter on date field '{field_name}' requires an ISO YYYY-MM-DD string."
            )
        _parse_iso_date(value, field_name=field_name)
    elif data_type == "timestamp":
        if not isinstance(value, str):
            raise AnalyticsPlanValidationError(
                f"Filter on timestamp field '{field_name}' requires an ISO date string."
            )
        _parse_iso_date(value[:10], field_name=field_name)
    elif data_type == "boolean":
        if not isinstance(value, bool):
            raise AnalyticsPlanValidationError(
                f"Filter on boolean field '{field_name}' requires a boolean."
            )
    elif data_type in ("string", "uuid") and not isinstance(value, str):
        raise AnalyticsPlanValidationError(
            f"Filter on text field '{field_name}' requires a string."
        )


def _validate_filter(spec: DatasetSpec, flt: AnalyticsFilter) -> None:
    if flt.field in FORBIDDEN_SCOPE_FIELDS:
        raise AnalyticsPlanValidationError(
            f"Filtering on scope field '{flt.field}' is forbidden; "
            "store access is enforced server-side."
        )
    field_spec = spec.fields.get(flt.field)
    if field_spec is None or not field_spec.filterable:
        raise AnalyticsPlanValidationError(
            f"Field '{flt.field}' cannot be filtered on dataset '{spec.key}'."
        )

    op = flt.operator
    val = flt.value
    dtype = field_spec.data_type

    if op in ("is_null", "is_not_null"):
        if val is not None:
            raise AnalyticsPlanValidationError(f"Operator '{op}' requires value=None.")
        return

    if val is None:
        raise AnalyticsPlanValidationError(f"Operator '{op}' requires a non-null value.")

    if op in ("eq", "neq"):
        if isinstance(val, list):
            raise AnalyticsPlanValidationError(f"Operator '{op}' requires a scalar value.")
        _check_scalar_type(val, dtype, field_name=flt.field)
        return

    if op in ("gt", "gte", "lt", "lte"):
        if dtype not in ("numeric", "date", "timestamp") or isinstance(val, list):
            raise AnalyticsPlanValidationError(
                f"Operator '{op}' requires a numeric or date scalar on '{flt.field}'."
            )
        _check_scalar_type(val, dtype, field_name=flt.field)
        return

    if op == "in":
        if not isinstance(val, list) or not val or len(val) > MAX_IN_LIST_LENGTH:
            raise AnalyticsPlanValidationError(
                f"Operator 'in' requires a non-empty list (max {MAX_IN_LIST_LENGTH} items)."
            )
        for item in val:
            _check_scalar_type(item, dtype, field_name=flt.field)
        return

    if op == "between":
        if dtype not in ("numeric", "date", "timestamp"):
            raise AnalyticsPlanValidationError(
                f"Operator 'between' is only allowed on numeric or date fields ('{flt.field}')."
            )
        if not isinstance(val, list) or len(val) != 2:
            raise AnalyticsPlanValidationError(
                "Operator 'between' requires a list of exactly 2 bounds."
            )
        _check_scalar_type(val[0], dtype, field_name=flt.field)
        _check_scalar_type(val[1], dtype, field_name=flt.field)
        if dtype == "numeric":
            if float(val[0]) > float(val[1]):
                raise AnalyticsPlanValidationError("Lower bound must not exceed upper bound.")
        elif str(val[0]) > str(val[1]):
            raise AnalyticsPlanValidationError("Start date must not exceed end date.")
        return

    if op in ("ilike_prefix", "ilike_contains"):
        if dtype != "string" or not isinstance(val, str) or len(val) > MAX_ILIKE_PREFIX_LEN:
            raise AnalyticsPlanValidationError(
                f"Operator '{op}' requires a string (max {MAX_ILIKE_PREFIX_LEN} chars)."
            )
        return

    raise AnalyticsPlanValidationError(f"Unsupported filter operator '{op}'.")


def validate_analytics_query_plan(
    plan: AnalyticsQueryPlan,
    *,
    actor_role: str,
    sim_today: date | None,
    app_env: str = "production",
    configured_min_group_size: int = DEFAULT_MIN_GROUP_SIZE,
) -> ValidatedAnalyticsQuery | None:
    """Validate an AnalyticsQueryPlan against the semantic catalog and security invariants.

    Returns None when plan.needs_clarification is True (zero SQL compilation or DB access).
    """
    if plan.needs_clarification:
        return None

    assert plan.dataset is not None
    spec = ANALYTICS_DATASET_CATALOG.get(plan.dataset)
    if spec is None:
        raise AnalyticsPlanValidationError(f"Unknown analytics dataset '{plan.dataset}'.")

    if actor_role not in spec.allowed_roles:
        raise AnalyticsPlanValidationError(
            f"Role '{actor_role}' is not authorized to query dataset '{spec.key}'."
        )

    # Deduplicate & verify dimensions
    seen_dims: set[str] = set()
    for dim in plan.dimensions:
        if dim in FORBIDDEN_SCOPE_FIELDS:
            raise AnalyticsPlanValidationError(
                f"Grouping by scope field '{dim}' is forbidden."
            )
        if dim in seen_dims:
            raise AnalyticsPlanValidationError(f"Duplicate dimension '{dim}'.")
        field_spec = spec.fields.get(dim)
        if field_spec is None or not field_spec.groupable:
            raise AnalyticsPlanValidationError(
                f"Dimension '{dim}' is not allowed on dataset '{spec.key}'."
            )
        seen_dims.add(dim)

    # Validate date_grain
    if plan.date_grain is not None:
        has_date_dim = any(spec.fields[d].is_date_axis for d in plan.dimensions)
        if not has_date_dim:
            raise AnalyticsPlanValidationError(
                "date_grain requires a date or timestamp dimension to be selected."
            )

    # Validate metrics & aggregations
    seen_aliases: set[str] = set()
    for metric in plan.metrics:
        if metric.alias in SQL_RESERVED_ALIASES:
            raise AnalyticsPlanValidationError(f"Metric alias '{metric.alias}' is reserved.")
        if metric.alias in seen_aliases or metric.alias in seen_dims:
            raise AnalyticsPlanValidationError(f"Conflicting metric alias '{metric.alias}'.")
        seen_aliases.add(metric.alias)

        if spec.allowed_aggs_override is not None and metric.agg not in spec.allowed_aggs_override:
            raise AnalyticsPlanValidationError(
                f"Aggregation '{metric.agg}' is not permitted on dataset '{spec.key}'."
            )
        field_spec = spec.fields.get(metric.field)
        if field_spec is None or not field_spec.metric_allowed:
            raise AnalyticsPlanValidationError(
                f"Field '{metric.field}' cannot be aggregated on dataset '{spec.key}'."
            )
        if metric.agg in ("sum", "avg") and field_spec.data_type != "numeric":
            raise AnalyticsPlanValidationError(
                f"Aggregation '{metric.agg}' requires a numeric field ('{metric.field}')."
            )
        if metric.agg in ("min", "max") and field_spec.data_type not in (
            "numeric",
            "date",
            "timestamp",
        ):
            raise AnalyticsPlanValidationError(
                f"Aggregation '{metric.agg}' requires a numeric or date field ('{metric.field}')."
            )

    # Validate server-catalog-defined calculated metrics
    for calc in plan.calculated_metrics:
        if spec.aggregation_only:
            raise AnalyticsPlanValidationError(
                f"Calculated metrics are not permitted on count-only dataset '{spec.key}'."
            )
        if calc.alias in SQL_RESERVED_ALIASES:
            raise AnalyticsPlanValidationError(f"Metric alias '{calc.alias}' is reserved.")
        if calc.alias in seen_aliases or calc.alias in seen_dims:
            raise AnalyticsPlanValidationError(f"Conflicting metric alias '{calc.alias}'.")
        if calc.key not in spec.calculated_metrics:
            raise AnalyticsPlanValidationError(
                f"Calculated metric '{calc.key}' is not available on dataset '{spec.key}'."
            )
        seen_aliases.add(calc.alias)

    # Validate post-aggregation HAVING thresholds (forbidden on aggregation_only datasets
    # to prevent threshold-probing / differencing of suppressed small groups).
    if plan.having and spec.aggregation_only:
        raise AnalyticsPlanValidationError(
            f"Custom HAVING filters are forbidden on count-only dataset '{spec.key}'."
        )
    for hv in plan.having:
        if hv.metric not in seen_aliases:
            raise AnalyticsPlanValidationError(
                f"HAVING metric '{hv.metric}' must match a declared metric alias."
            )
        if not _is_strict_numeric(hv.value):
            raise AnalyticsPlanValidationError(
                f"HAVING threshold for '{hv.metric}' requires a numeric value."
            )

    # Enforce strong aggregation-only invariants
    if spec.aggregation_only and not plan.metrics:
        raise AnalyticsPlanValidationError(
            f"Dataset '{spec.key}' requires count aggregation; raw rows cannot be returned."
        )
    if len(plan.filters) > spec.max_filters:
        raise AnalyticsPlanValidationError(
            f"Dataset '{spec.key}' allows at most {spec.max_filters} filters."
        )

    for flt in plan.filters:
        _validate_filter(spec, flt)

    # Resolve date range using simulated store clock ONLY (never host OS clock)
    resolved_range: ResolvedDateRange | None = None
    if plan.date_range is not None:
        dr = plan.date_range
        dr_field_spec = spec.fields.get(dr.date_field)
        if dr_field_spec is None or not dr_field_spec.is_date_axis:
            raise AnalyticsPlanValidationError(
                f"'{dr.date_field}' is not a valid date field on dataset '{spec.key}'."
            )
        has_rel = dr.relative_period is not None
        has_abs = dr.start_date is not None or dr.end_date is not None
        if has_rel and has_abs:
            raise AnalyticsPlanValidationError(
                "Specify either relative_period or start_date/end_date, not both."
            )
        if has_rel:
            if sim_today is None:
                raise AnalyticsPlanValidationError(
                    "Store clock context is required for relative date periods."
                )
            assert dr.relative_period is not None
            s_dt, e_dt = resolve_relative_period(dr.relative_period, sim_today=sim_today)
        else:
            if dr.start_date is None or dr.end_date is None:
                raise AnalyticsPlanValidationError(
                    "Both start_date and end_date are required for explicit date ranges."
                )
            s_dt = _parse_iso_date(dr.start_date, field_name="start_date")
            e_dt = _parse_iso_date(dr.end_date, field_name="end_date")
        if e_dt < s_dt:
            raise AnalyticsPlanValidationError("end_date must be on or after start_date.")
        if (e_dt - s_dt).days > spec.max_date_window_days:
            raise AnalyticsPlanValidationError(
                f"Date range exceeds maximum allowed window of {spec.max_date_window_days} days."
            )
        resolved_range = ResolvedDateRange(
            date_field=dr.date_field, start_date=s_dt, end_date=e_dt
        )

    # Resolve comparison range if requested
    comp_range: ResolvedDateRange | None = None
    if plan.comparison is not None:
        if resolved_range is None:
            raise AnalyticsPlanValidationError("comparison requires a date_range.")
        if plan.comparison.type == "previous_period":
            if plan.comparison.start_date is not None or plan.comparison.end_date is not None:
                raise AnalyticsPlanValidationError(
                    "previous_period comparison must not specify start_date or end_date."
                )
            span = (resolved_range.end_date - resolved_range.start_date).days + 1
            comp_end = resolved_range.start_date - timedelta(days=1)
            comp_start = comp_end - timedelta(days=span - 1)
        else:
            if plan.comparison.start_date is None or plan.comparison.end_date is None:
                raise AnalyticsPlanValidationError(
                    "custom_range comparison requires both start_date and end_date."
                )
            comp_start = _parse_iso_date(plan.comparison.start_date, field_name="start_date")
            comp_end = _parse_iso_date(plan.comparison.end_date, field_name="end_date")
            if comp_end < comp_start:
                raise AnalyticsPlanValidationError("Comparison end_date must be >= start_date.")
            if (comp_end - comp_start).days > spec.max_date_window_days:
                raise AnalyticsPlanValidationError("Comparison date range exceeds maximum window.")
        comp_range = ResolvedDateRange(
            date_field=resolved_range.date_field,
            start_date=comp_start,
            end_date=comp_end,
        )

    # Validate function window for simulated-clock sales_inventory function
    fn_window: tuple[date, date] | None = None
    if spec.is_function:
        if resolved_range is not None:
            fn_window = (resolved_range.start_date, resolved_range.end_date)
        elif sim_today is not None:
            fn_window = (sim_today - timedelta(days=29), sim_today)
        else:
            raise AnalyticsPlanValidationError(
                "Explicit date_range is required for sales_inventory queries without store clock."
            )

    # Validate order_by references only selected dimensions or metric aliases
    allowed_order = seen_dims | seen_aliases
    for ob in plan.order_by:
        if ob.field not in allowed_order:
            raise AnalyticsPlanValidationError(
                f"order_by field '{ob.field}' must match a selected dimension or metric alias."
            )

    # Enforce minimum group size (never < 5 in production)
    effective_min_group = 1
    if spec.aggregation_only:
        floor = DEFAULT_MIN_GROUP_SIZE if app_env == "production" else 1
        effective_min_group = max(floor, int(configured_min_group_size))

    return ValidatedAnalyticsQuery(
        dataset=spec,
        dimensions=tuple(plan.dimensions),
        date_grain=plan.date_grain,
        metrics=tuple(plan.metrics),
        calculated_metrics=tuple(plan.calculated_metrics),
        filters=tuple(plan.filters),
        having=tuple(plan.having),
        date_range=resolved_range,
        comparison_range=comp_range,
        order_by=tuple(plan.order_by),
        limit=max(1, min(int(plan.limit), 200)),
        min_group_size=effective_min_group,
        function_window=fn_window,
    )

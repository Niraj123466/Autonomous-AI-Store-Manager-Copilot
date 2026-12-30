"""Deterministic parameterized SQL compiler for validated analytics queries."""

from dataclasses import dataclass, replace
from decimal import Decimal, InvalidOperation
from typing import Any

from app.services.analytics_query_validator import ValidatedAnalyticsQuery

_AGG_SQL: dict[str, str] = {
    "sum": "SUM({col})",
    "avg": "AVG({col})",
    "count": "COUNT({col})",
    "count_distinct": "COUNT(DISTINCT {col})",
    "min": "MIN({col})",
    "max": "MAX({col})",
}

_SCALAR_OP_SQL: dict[str, str] = {
    "eq": "=",
    "neq": "<>",
    "gt": ">",
    "gte": ">=",
    "lt": "<",
    "lte": "<=",
}


def _escape_like_pattern(raw: str) -> str:
    return raw.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _escape_like_prefix(prefix: str) -> str:
    return f"{_escape_like_pattern(prefix)}%"


def _escape_like_contains(term: str) -> str:
    return f"%{_escape_like_pattern(term)}%"


@dataclass(frozen=True)
class CompiledAnalyticsQuery:
    """Trusted compiled SQL object accepted by AnalyticsService.execute_compiled_query."""

    sql_text: str
    params: dict[str, Any]
    dataset_key: str
    target_label: str
    limit: int
    aggregation_only: bool
    safe_audit_metadata: dict[str, Any]


def compile_analytics_query(validated: ValidatedAnalyticsQuery) -> CompiledAnalyticsQuery:
    """Compile a ValidatedAnalyticsQuery into strictly parameterized read-only SELECT SQL."""
    spec = validated.dataset
    params: dict[str, Any] = {}
    param_idx = 0

    def bind(value: Any) -> str:
        nonlocal param_idx
        key = f"p_{param_idx}"
        param_idx += 1
        params[key] = value
        return f":{key}"

    select_parts: list[str] = []
    group_by_parts: list[str] = []
    order_allowed: dict[str, str] = {}
    metric_sql_exprs: dict[str, str] = {}

    for dim in validated.dimensions:
        field_spec = spec.fields[dim]
        if validated.date_grain is not None and field_spec.is_date_axis:
            expr = f"DATE_TRUNC('{validated.date_grain}', {dim})::date"
            select_parts.append(f"{expr} AS {dim}")
            group_by_parts.append(expr)
            order_allowed[dim] = dim
        else:
            select_parts.append(dim)
            group_by_parts.append(dim)
            order_allowed[dim] = dim

    for metric in validated.metrics:
        sql_tmpl = _AGG_SQL[metric.agg]
        expr = sql_tmpl.format(col=metric.field)
        select_parts.append(f"{expr} AS {metric.alias}")
        order_allowed[metric.alias] = metric.alias
        metric_sql_exprs[metric.alias] = expr

    for calc in validated.calculated_metrics:
        calc_spec = spec.calculated_metrics[calc.key]
        expr = calc_spec.sql_expr
        select_parts.append(f"{expr} AS {calc.alias}")
        order_allowed[calc.alias] = calc.alias
        metric_sql_exprs[calc.alias] = expr

    # Source clause (always static catalog identifier; function takes bound store-clock dates)
    if spec.is_function:
        assert validated.function_window is not None
        fn_start_ph = bind(validated.function_window[0])
        fn_end_ph = bind(validated.function_window[1])
        from_clause = f"{spec.sql_source}({fn_start_ph}, {fn_end_ph})"
    else:
        from_clause = spec.sql_source

    where_clauses: list[str] = []

    if validated.date_range is not None and not spec.is_function:
        dr = validated.date_range
        dr_spec = spec.fields[dr.date_field]
        start_ph = bind(dr.start_date)
        end_ph = bind(dr.end_date)
        if dr_spec.data_type == "timestamp":
            where_clauses.append(f"{dr.date_field}::date >= {start_ph}")
            where_clauses.append(f"{dr.date_field}::date <= {end_ph}")
        else:
            where_clauses.append(f"{dr.date_field} >= {start_ph}")
            where_clauses.append(f"{dr.date_field} <= {end_ph}")

    for flt in validated.filters:
        col = flt.field
        op = flt.operator
        if op == "is_null":
            where_clauses.append(f"{col} IS NULL")
        elif op == "is_not_null":
            where_clauses.append(f"{col} IS NOT NULL")
        elif op in _SCALAR_OP_SQL:
            ph = bind(flt.value)
            where_clauses.append(f"{col} {_SCALAR_OP_SQL[op]} {ph}")
        elif op == "in":
            assert isinstance(flt.value, list)
            phs = ", ".join(bind(item) for item in flt.value)
            where_clauses.append(f"{col} IN ({phs})")
        elif op == "between":
            assert isinstance(flt.value, list) and len(flt.value) == 2
            lo_ph = bind(flt.value[0])
            hi_ph = bind(flt.value[1])
            where_clauses.append(f"{col} BETWEEN {lo_ph} AND {hi_ph}")
        elif op == "ilike_prefix":
            assert isinstance(flt.value, str)
            pat_ph = bind(_escape_like_prefix(flt.value))
            where_clauses.append(f"{col} ILIKE {pat_ph} ESCAPE '\\'")
        elif op == "ilike_contains":
            assert isinstance(flt.value, str)
            pat_ph = bind(_escape_like_contains(flt.value))
            where_clauses.append(f"{col} ILIKE {pat_ph} ESCAPE '\\'")

    sql_parts: list[str] = [
        f"SELECT {', '.join(select_parts)}",
        f"FROM {from_clause}",
    ]
    if where_clauses:
        sql_parts.append(f"WHERE {' AND '.join(where_clauses)}")
    has_agg = bool(validated.metrics or validated.calculated_metrics)
    if (has_agg or validated.date_grain is not None) and group_by_parts:
        sql_parts.append(f"GROUP BY {', '.join(group_by_parts)}")
    having_clauses: list[str] = []
    if spec.aggregation_only:
        min_ph = bind(validated.min_group_size)
        having_clauses.append(f"COUNT(*) >= {min_ph}")
    for hv in validated.having:
        hv_expr = metric_sql_exprs[hv.metric]
        hv_ph = bind(hv.value)
        having_clauses.append(f"{hv_expr} {_SCALAR_OP_SQL[hv.operator]} {hv_ph}")
    if having_clauses:
        sql_parts.append(f"HAVING {' AND '.join(having_clauses)}")

    order_parts: list[str] = []
    for ob in validated.order_by:
        direction = "ASC" if ob.direction == "asc" else "DESC"
        order_parts.append(f"{order_allowed[ob.field]} {direction}")
    if order_parts:
        sql_parts.append(f"ORDER BY {', '.join(order_parts)}")
    elif validated.dimensions:
        sql_parts.append(f"ORDER BY {validated.dimensions[0]} ASC")

    # Fetch limit + 1 to detect truncation accurately without an extra COUNT query.
    params["lim"] = validated.limit + 1
    sql_parts.append("LIMIT :lim")

    return CompiledAnalyticsQuery(
        sql_text=" ".join(sql_parts),
        params=params,
        dataset_key=spec.key,
        target_label=spec.sql_source,
        limit=validated.limit,
        aggregation_only=spec.aggregation_only,
        safe_audit_metadata={
            "dataset": spec.key,
            "dimensions": list(validated.dimensions),
            "metrics": [m.alias for m in validated.metrics],
            "calculated_metrics": [c.key for c in validated.calculated_metrics],
            "filter_count": len(validated.filters),
            "having_count": len(validated.having),
            "aggregation_only": spec.aggregation_only,
            "limit": validated.limit,
        },
    )


def compile_comparison_query(
    validated: ValidatedAnalyticsQuery,
) -> CompiledAnalyticsQuery | None:
    """Compile the companion comparison-period query when validated.comparison_range is set."""
    comp_range = validated.comparison_range
    if comp_range is None:
        return None
    fn_window = (
        (comp_range.start_date, comp_range.end_date)
        if validated.dataset.is_function
        else None
    )
    comp_validated = replace(
        validated,
        date_range=comp_range,
        comparison_range=None,
        function_window=fn_window,
    )
    compiled = compile_analytics_query(comp_validated)
    return replace(
        compiled,
        safe_audit_metadata={
            **compiled.safe_audit_metadata,
            "comparison_period": True,
        },
    )


def _to_decimal(value: Any) -> Decimal | None:
    """Convert numeric database values cleanly to Decimal without float drift."""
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


def _metric_delta(
    current_val: Any, previous_val: Any
) -> dict[str, str | None]:
    """Compute exact absolute and percentage change with safe zero-denominator handling."""
    cur_dec = _to_decimal(current_val)
    prev_dec = _to_decimal(previous_val)
    if cur_dec is None or prev_dec is None:
        return {
            "current": str(cur_dec) if cur_dec is not None else None,
            "previous": str(prev_dec) if prev_dec is not None else None,
            "delta": None,
            "pct_change": None,
        }
    delta = cur_dec - prev_dec
    pct_change: str | None = None
    if prev_dec != Decimal("0"):
        pct_change = str(((delta / prev_dec) * Decimal("100")).quantize(Decimal("0.01")))
    return {
        "current": str(cur_dec),
        "previous": str(prev_dec),
        "delta": str(delta),
        "pct_change": pct_change,
    }


def _row_has_data(row: dict[str, Any] | None, metric_aliases: list[str]) -> bool:
    if not row:
        return False
    return any(row.get(alias) is not None for alias in metric_aliases)


def build_comparison_payload(
    validated: ValidatedAnalyticsQuery,
    *,
    current_rows: list[dict[str, Any]],
    previous_rows: list[dict[str, Any]],
    previous_truncated: bool,
) -> dict[str, Any]:
    """Build deterministic period-over-period comparison data for synthesis and metadata."""
    assert validated.date_range is not None
    assert validated.comparison_range is not None
    dims = list(validated.dimensions)
    metric_aliases = [m.alias for m in validated.metrics] + [
        c.alias for c in validated.calculated_metrics
    ]

    payload: dict[str, Any] = {
        "current_period": {
            "start_date": validated.date_range.start_date.isoformat(),
            "end_date": validated.date_range.end_date.isoformat(),
        },
        "comparison_period": {
            "start_date": validated.comparison_range.start_date.isoformat(),
            "end_date": validated.comparison_range.end_date.isoformat(),
        },
        "previous_rows": previous_rows,
        "previous_row_count": len(previous_rows),
        "previous_truncated": previous_truncated,
    }

    if not dims:
        cur_row = current_rows[0] if current_rows else None
        prev_row = previous_rows[0] if previous_rows else None
        payload["current_has_data"] = _row_has_data(cur_row, metric_aliases)
        payload["previous_has_data"] = _row_has_data(prev_row, metric_aliases)
        payload["changes"] = {
            alias: _metric_delta(
                cur_row.get(alias) if cur_row else None,
                prev_row.get(alias) if prev_row else None,
            )
            for alias in metric_aliases
        }
        return payload

    def _dim_key(row: dict[str, Any]) -> tuple[str, ...]:
        return tuple("" if row.get(d) is None else str(row.get(d)) for d in dims)

    cur_map = {_dim_key(r): r for r in current_rows}
    prev_map = {_dim_key(r): r for r in previous_rows}
    ordered_keys = list(cur_map.keys()) + [k for k in prev_map if k not in cur_map]

    payload["current_has_data"] = bool(current_rows)
    payload["previous_has_data"] = bool(previous_rows)
    group_comparisons: list[dict[str, Any]] = []
    for key in ordered_keys:
        c_row = cur_map.get(key)
        p_row = prev_map.get(key)
        dim_values = {
            d: (c_row.get(d) if c_row is not None else p_row.get(d) if p_row is not None else None)
            for d in dims
        }
        group_comparisons.append(
            {
                "dimensions": dim_values,
                "changes": {
                    alias: _metric_delta(
                        c_row.get(alias) if c_row else None,
                        p_row.get(alias) if p_row else None,
                    )
                    for alias in metric_aliases
                },
            }
        )
    payload["group_comparisons"] = group_comparisons
    return payload


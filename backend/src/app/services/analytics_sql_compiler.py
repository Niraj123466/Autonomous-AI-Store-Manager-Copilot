"""Deterministic parameterized SQL compiler for validated analytics queries."""

from dataclasses import dataclass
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


def _escape_like_prefix(prefix: str) -> str:
    escaped = prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"{escaped}%"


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

    sql_parts: list[str] = [
        f"SELECT {', '.join(select_parts)}",
        f"FROM {from_clause}",
    ]
    if where_clauses:
        sql_parts.append(f"WHERE {' AND '.join(where_clauses)}")
    if validated.metrics and group_by_parts:
        sql_parts.append(f"GROUP BY {', '.join(group_by_parts)}")
    if spec.aggregation_only:
        min_ph = bind(validated.min_group_size)
        sql_parts.append(f"HAVING COUNT(*) >= {min_ph}")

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
            "filter_count": len(validated.filters),
            "aggregation_only": spec.aggregation_only,
            "limit": validated.limit,
        },
    )


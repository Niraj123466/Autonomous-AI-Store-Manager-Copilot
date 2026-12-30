"""Server-controlled semantic catalog for Milestone 2 dynamic analytics.

This module is the SOLE source of SQL identifiers for compiled analytics queries.
"""

from dataclasses import dataclass, field
from typing import Literal

FieldDataType = Literal["string", "numeric", "date", "timestamp", "uuid", "boolean"]

FORBIDDEN_SCOPE_FIELDS: frozenset[str] = frozenset(
    {"organization_id", "store_id", "store_code"}
)

SQL_RESERVED_ALIASES: frozenset[str] = frozenset(
    {
        "select",
        "from",
        "where",
        "group",
        "order",
        "having",
        "limit",
        "offset",
        "union",
        "join",
        "insert",
        "update",
        "delete",
        "drop",
        "alter",
        "create",
        "with",
        "case",
        "when",
        "then",
        "else",
        "end",
        "all",
        "distinct",
        "as",
    }
)


@dataclass(frozen=True)
class FieldSpec:
    """Metadata for a single allowlisted dataset column."""

    name: str
    data_type: FieldDataType
    groupable: bool = True
    filterable: bool = True
    metric_allowed: bool = False
    is_date_axis: bool = False


@dataclass(frozen=True)
class CalculatedMetricSpec:
    """Server-controlled SQL aggregate expression for a named calculated metric."""

    key: str
    sql_expr: str
    description: str


@dataclass(frozen=True)
class DatasetSpec:
    """Immutable allowlist definition for one curated analytics view or SQL function."""

    key: str
    sql_source: str  # e.g. 'analytics.v_daily_sales' or 'analytics.fn_sales_inventory_window'
    is_function: bool
    fields: dict[str, FieldSpec]
    default_date_field: str | None = None
    allowed_roles: frozenset[str] = frozenset({"Administrator", "Manager"})
    aggregation_only: bool = False
    allowed_aggs_override: frozenset[str] | None = None
    max_filters: int = 10
    min_group_size: int = 1
    max_date_window_days: int = 366
    calculated_metrics: dict[str, CalculatedMetricSpec] = field(default_factory=dict)


def _f(
    name: str,
    data_type: FieldDataType,
    *,
    groupable: bool = True,
    filterable: bool = True,
    metric_allowed: bool = False,
    is_date_axis: bool = False,
) -> FieldSpec:
    return FieldSpec(
        name=name,
        data_type=data_type,
        groupable=groupable,
        filterable=filterable,
        metric_allowed=metric_allowed,
        is_date_axis=is_date_axis,
    )


def _field_map(*items: FieldSpec) -> dict[str, FieldSpec]:
    return {item.name: item for item in items}


def _calc_map(*items: CalculatedMetricSpec) -> dict[str, CalculatedMetricSpec]:
    return {item.key: item for item in items}


ANALYTICS_DATASET_CATALOG: dict[str, DatasetSpec] = {
    "daily_sales": DatasetSpec(
        key="daily_sales",
        sql_source="analytics.v_daily_sales",
        is_function=False,
        default_date_field="sale_date",
        fields=_field_map(
            _f("store_name", "string"),
            _f("sku_code", "string", metric_allowed=True),
            _f("sku_name", "string"),
            _f("category", "string"),
            _f("sale_date", "date", is_date_axis=True, metric_allowed=True),
            _f("quantity", "numeric", groupable=False, metric_allowed=True),
            _f("total_amount", "numeric", groupable=False, metric_allowed=True),
        ),
        calculated_metrics=_calc_map(
            CalculatedMetricSpec(
                key="revenue_per_unit",
                sql_expr="ROUND(SUM(total_amount) / NULLIF(SUM(quantity), 0), 2)",
                description="Average selling price per unit sold.",
            ),
        ),
    ),
    "pos_transactions": DatasetSpec(
        key="pos_transactions",
        sql_source="analytics.v_pos_transactions",
        is_function=False,
        default_date_field="occurred_at",
        fields=_field_map(
            _f("id", "uuid", groupable=False, filterable=False, metric_allowed=True),
            _f("transaction_type", "string"),
            _f("occurred_at", "timestamp", is_date_axis=True, metric_allowed=True),
            _f("total_amount", "numeric", groupable=False, metric_allowed=True),
        ),
        calculated_metrics=_calc_map(
            CalculatedMetricSpec(
                key="avg_transaction_value",
                sql_expr="ROUND(SUM(total_amount) / NULLIF(COUNT(id), 0), 2)",
                description="Average POS transaction value (AOV / basket value).",
            ),
        ),
    ),
    "pos_transaction_items": DatasetSpec(
        key="pos_transaction_items",
        sql_source="analytics.v_pos_transaction_items",
        is_function=False,
        default_date_field="occurred_at",
        fields=_field_map(
            _f("sku_code", "string", metric_allowed=True),
            _f("category", "string"),
            _f("transaction_type", "string"),
            _f("occurred_at", "timestamp", is_date_axis=True, metric_allowed=True),
            _f("quantity", "numeric", groupable=False, metric_allowed=True),
            _f("unit_price", "numeric", groupable=False, metric_allowed=True),
            _f("line_total", "numeric", groupable=False, metric_allowed=True),
        ),
    ),
    "inventory_health": DatasetSpec(
        key="inventory_health",
        sql_source="analytics.v_inventory_health",
        is_function=False,
        default_date_field="updated_at",
        fields=_field_map(
            _f("warehouse_code", "string"),
            _f("warehouse_name", "string"),
            _f("warehouse_type", "string"),
            _f("sku_code", "string", metric_allowed=True),
            _f("sku_name", "string"),
            _f("category", "string"),
            _f("reorder_level", "numeric", groupable=False, metric_allowed=True),
            _f("backroom_quantity", "numeric", groupable=False, metric_allowed=True),
            _f("shelf_quantity", "numeric", groupable=False, metric_allowed=True),
            _f("reserved_quantity", "numeric", groupable=False, metric_allowed=True),
            _f("available_quantity", "numeric", groupable=False, metric_allowed=True),
            _f("updated_at", "timestamp", is_date_axis=True),
        ),
    ),
    "sku_catalog": DatasetSpec(
        key="sku_catalog",
        sql_source="analytics.v_sku_catalog",
        is_function=False,
        fields=_field_map(
            _f("sku_code", "string", metric_allowed=True),
            _f("name", "string"),
            _f("category", "string"),
            _f("unit_price", "numeric", groupable=False, metric_allowed=True),
            _f("reorder_level", "numeric", groupable=False, metric_allowed=True),
        ),
    ),
    "sales_targets": DatasetSpec(
        key="sales_targets",
        sql_source="analytics.v_sales_targets",
        is_function=False,
        default_date_field="target_date",
        fields=_field_map(
            _f("target_date", "date", is_date_axis=True, metric_allowed=True),
            _f("target_amount", "numeric", groupable=False, metric_allowed=True),
        ),
    ),
    "stock_movements": DatasetSpec(
        key="stock_movements",
        sql_source="analytics.v_stock_movements",
        is_function=False,
        default_date_field="occurred_at",
        fields=_field_map(
            _f("sku_code", "string", metric_allowed=True),
            _f("category", "string"),
            _f("movement_type", "string"),
            _f("quantity_delta", "numeric", groupable=False, metric_allowed=True),
            _f("occurred_at", "timestamp", is_date_axis=True, metric_allowed=True),
        ),
    ),
    "purchase_orders": DatasetSpec(
        key="purchase_orders",
        sql_source="analytics.v_purchase_orders",
        is_function=False,
        default_date_field="ordered_at",
        fields=_field_map(
            _f("po_number", "string", metric_allowed=True),
            _f("supplier_code", "string"),
            _f("supplier_name", "string"),
            _f("sku_code", "string", metric_allowed=True),
            _f("ordered_quantity", "numeric", groupable=False, metric_allowed=True),
            _f("unit_cost", "numeric", groupable=False, metric_allowed=True),
            _f("status", "string"),
            _f("ordered_at", "timestamp", is_date_axis=True, metric_allowed=True),
            _f("expected_delivery_at", "timestamp", is_date_axis=True),
            _f("received_at", "timestamp", is_date_axis=True),
        ),
        calculated_metrics=_calc_map(
            CalculatedMetricSpec(
                key="total_po_spend",
                sql_expr="ROUND(SUM(ordered_quantity * unit_cost), 2)",
                description="Total purchase order spend (ordered_quantity * unit_cost).",
            ),
        ),
    ),
    "purchase_orders_enriched": DatasetSpec(
        key="purchase_orders_enriched",
        sql_source="analytics.v_purchase_orders_enriched",
        is_function=False,
        default_date_field="ordered_at",
        fields=_field_map(
            _f("po_number", "string", metric_allowed=True),
            _f("supplier_code", "string"),
            _f("supplier_name", "string"),
            _f("sku_code", "string", metric_allowed=True),
            _f("sku_name", "string"),
            _f("category", "string"),
            _f("ordered_quantity", "numeric", groupable=False, metric_allowed=True),
            _f("unit_cost", "numeric", groupable=False, metric_allowed=True),
            _f("line_total", "numeric", groupable=False, metric_allowed=True),
            _f("status", "string"),
            _f("ordered_at", "timestamp", is_date_axis=True, metric_allowed=True),
            _f("expected_delivery_at", "timestamp", is_date_axis=True),
            _f("received_at", "timestamp", is_date_axis=True),
        ),
    ),
    "suppliers": DatasetSpec(
        key="suppliers",
        sql_source="analytics.v_suppliers",
        is_function=False,
        fields=_field_map(
            _f("supplier_code", "string", metric_allowed=True),
            _f("name", "string"),
            _f("lead_time_days", "numeric", groupable=False, metric_allowed=True),
            _f("is_active", "boolean"),
        ),
    ),
    "sales_vs_targets": DatasetSpec(
        key="sales_vs_targets",
        sql_source="analytics.v_sales_vs_targets",
        is_function=False,
        default_date_field="sale_date",
        fields=_field_map(
            _f("sale_date", "date", is_date_axis=True, metric_allowed=True),
            _f("units_sold", "numeric", groupable=False, metric_allowed=True),
            _f("actual_sales", "numeric", groupable=False, metric_allowed=True),
            _f("target_amount", "numeric", groupable=False, metric_allowed=True),
            _f("variance_amount", "numeric", groupable=False, metric_allowed=True),
            _f("attainment_pct", "numeric", groupable=False, metric_allowed=True),
        ),
        calculated_metrics=_calc_map(
            CalculatedMetricSpec(
                key="target_variance",
                sql_expr="ROUND(SUM(actual_sales) - SUM(target_amount), 2)",
                description="Actual sales minus target amount across the selected scope.",
            ),
            CalculatedMetricSpec(
                key="target_attainment_pct",
                sql_expr="ROUND((SUM(actual_sales) / NULLIF(SUM(target_amount), 0)) * 100.0, 2)",
                description="Percentage of sales target achieved.",
            ),
        ),
    ),
    "shift_coverage_gap": DatasetSpec(
        key="shift_coverage_gap",
        sql_source="analytics.v_shift_coverage_gap",
        is_function=False,
        default_date_field="shift_date",
        fields=_field_map(
            _f("shift_date", "date", is_date_axis=True),
            _f("role_required", "string"),
            _f("scheduled_count", "numeric", groupable=False, metric_allowed=True),
            _f("required_count", "numeric", groupable=False, metric_allowed=True),
            _f("gap_count", "numeric", groupable=False, metric_allowed=True),
        ),
        calculated_metrics=_calc_map(
            CalculatedMetricSpec(
                key="staffing_gap",
                sql_expr="SUM(scheduled_count) - SUM(required_count)",
                description="Scheduled headcount minus required headcount (negative = shortage).",
            ),
            CalculatedMetricSpec(
                key="coverage_pct",
                sql_expr=(
                    "ROUND((SUM(scheduled_count)::numeric / NULLIF(SUM(required_count), 0)) "
                    "* 100.0, 2)"
                ),
                description="Percentage of required staffing covered by scheduled shifts.",
            ),
        ),
    ),
    "purchase_requisitions": DatasetSpec(
        key="purchase_requisitions",
        sql_source="analytics.v_purchase_requisitions",
        is_function=False,
        default_date_field="requested_at",
        fields=_field_map(
            _f("sku_code", "string", metric_allowed=True),
            _f("supplier_code", "string"),
            _f("requested_quantity", "numeric", groupable=False, metric_allowed=True),
            _f("status", "string"),
            _f("requested_at", "timestamp", is_date_axis=True, metric_allowed=True),
        ),
    ),
    "transfer_requests": DatasetSpec(
        key="transfer_requests",
        sql_source="analytics.v_transfer_requests",
        is_function=False,
        default_date_field="created_at",
        fields=_field_map(
            _f("sku_code", "string", metric_allowed=True),
            _f("requested_quantity", "numeric", groupable=False, metric_allowed=True),
            _f("status", "string"),
            _f("created_at", "timestamp", is_date_axis=True, metric_allowed=True),
        ),
    ),
    "shift_coverage": DatasetSpec(
        key="shift_coverage",
        sql_source="analytics.v_shift_coverage",
        is_function=False,
        default_date_field="shift_date",
        fields=_field_map(
            _f("id", "uuid", groupable=False, filterable=False, metric_allowed=True),
            _f("shift_date", "date", is_date_axis=True),
            _f("start_time", "timestamp", groupable=False, filterable=True, is_date_axis=True),
            _f("end_time", "timestamp", groupable=False, filterable=True, is_date_axis=True),
            _f("role_required", "string"),
            _f("status", "string"),
        ),
    ),
    "shift_coverage_requirements": DatasetSpec(
        key="shift_coverage_requirements",
        sql_source="analytics.v_shift_coverage_requirements",
        is_function=False,
        default_date_field="shift_date",
        fields=_field_map(
            _f("shift_date", "date", is_date_axis=True),
            _f("window_start", "timestamp", groupable=False, filterable=True, is_date_axis=True),
            _f("window_end", "timestamp", groupable=False, filterable=True, is_date_axis=True),
            _f("role_required", "string"),
            _f("required_count", "numeric", groupable=False, metric_allowed=True),
        ),
    ),
    "monitoring_findings": DatasetSpec(
        key="monitoring_findings",
        sql_source="analytics.v_monitoring_findings",
        is_function=False,
        default_date_field="first_detected_at",
        fields=_field_map(
            _f("id", "uuid", groupable=False, filterable=False, metric_allowed=True),
            _f("activity_id", "string"),
            _f("severity", "string"),
            _f("status", "string"),
            _f("title", "string"),
            _f("first_detected_at", "timestamp", is_date_axis=True, metric_allowed=True),
            _f("last_observed_at", "timestamp", is_date_axis=True),
            _f("resolved_at", "timestamp", is_date_axis=True),
        ),
    ),
    # Strong aggregation-only confidential / staff-adjacent datasets
    "operational_tasks": DatasetSpec(
        key="operational_tasks",
        sql_source="analytics.v_operational_tasks",
        is_function=False,
        default_date_field="due_date",
        aggregation_only=True,
        allowed_aggs_override=frozenset({"count"}),
        max_filters=3,
        min_group_size=5,
        fields=_field_map(
            _f("id", "uuid", groupable=False, filterable=False, metric_allowed=True),
            _f("priority", "string"),
            _f("status", "string"),
            _f("escalation_level", "numeric", groupable=True, filterable=True),
            _f("due_date", "date", groupable=False, filterable=True, is_date_axis=True),
            _f("created_date", "date", groupable=False, filterable=True, is_date_axis=True),
        ),
    ),
    "customer_complaints": DatasetSpec(
        key="customer_complaints",
        sql_source="analytics.v_customer_complaints",
        is_function=False,
        default_date_field="reported_date",
        aggregation_only=True,
        allowed_aggs_override=frozenset({"count"}),
        max_filters=3,
        min_group_size=5,
        fields=_field_map(
            _f("id", "uuid", groupable=False, filterable=False, metric_allowed=True),
            _f("category", "string"),
            _f("severity", "string"),
            _f("reported_date", "date", groupable=True, filterable=True, is_date_axis=True),
        ),
    ),
    "service_tickets": DatasetSpec(
        key="service_tickets",
        sql_source="analytics.v_service_tickets",
        is_function=False,
        default_date_field="created_date",
        aggregation_only=True,
        allowed_aggs_override=frozenset({"count"}),
        max_filters=3,
        min_group_size=5,
        fields=_field_map(
            _f("id", "uuid", groupable=False, filterable=False, metric_allowed=True),
            _f("priority", "string"),
            _f("status", "string"),
            _f("assigned_queue", "string"),
            _f("created_date", "date", groupable=True, filterable=True, is_date_axis=True),
            _f("sla_due_date", "date", groupable=False, filterable=True, is_date_axis=True),
        ),
    ),
    # Simulated-clock-aware pre-aggregated sales + inventory function (zero fan-out)
    "sales_inventory": DatasetSpec(
        key="sales_inventory",
        sql_source="analytics.fn_sales_inventory_window",
        is_function=True,
        default_date_field="last_sale_date",
        fields=_field_map(
            _f("sku_code", "string", metric_allowed=True),
            _f("sku_name", "string"),
            _f("category", "string"),
            _f("unit_price", "numeric", groupable=False, metric_allowed=True),
            _f("reorder_level", "numeric", groupable=False, metric_allowed=True),
            _f("on_hand_quantity", "numeric", groupable=False, metric_allowed=True),
            _f("reserved_quantity", "numeric", groupable=False, metric_allowed=True),
            _f("available_quantity", "numeric", groupable=False, metric_allowed=True),
            _f("total_units_sold", "numeric", groupable=False, metric_allowed=True),
            _f("total_revenue", "numeric", groupable=False, metric_allowed=True),
            _f("last_sale_date", "date", is_date_axis=True, metric_allowed=True),
        ),
        calculated_metrics=_calc_map(
            CalculatedMetricSpec(
                key="sell_through_pct",
                sql_expr=(
                    "ROUND((SUM(total_units_sold)::numeric / NULLIF(SUM(total_units_sold) + "
                    "SUM(available_quantity), 0)) * 100.0, 2)"
                ),
                description="Units sold as a % of total units sold plus available stock.",
            ),
            CalculatedMetricSpec(
                key="stock_to_reorder_ratio",
                sql_expr=(
                    "ROUND(SUM(available_quantity)::numeric / NULLIF(SUM(reorder_level), 0), 2)"
                ),
                description="Ratio of available stock to reorder level threshold.",
            ),
        ),
    ),
}


"""Add curated Milestone C retail analytics views (sales vs target, staffing gap, suppliers, POs).

Revision ID: 0020_analytics_retail_views
Revises: 0019_copilot_analytics_views
Create Date: 2026-12-29 13:10:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0020_analytics_retail_views"
down_revision: str | Sequence[str] | None = "0019_copilot_analytics_views"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'analytics_readonly') THEN
                RAISE EXCEPTION
                    'Pre-provisioned role analytics_readonly does not exist.';
            END IF;
        END
        $$;
        """
    )

    # Grant safe non-PII supplier directory columns (contact_email remains strictly denied).
    op.execute(
        """
        GRANT SELECT (lead_time_days, is_active) ON public.suppliers TO analytics_readonly;
        """
    )

    # 1. Safe supplier directory view (excludes contact_email)
    op.execute(
        """
        CREATE VIEW analytics.v_suppliers
        WITH (security_invoker = true) AS
        SELECT
            sup.id,
            s.organization_id,
            sup.store_id,
            s.code AS store_code,
            sup.supplier_code,
            sup.name,
            sup.lead_time_days,
            sup.is_active
        FROM public.suppliers sup
        JOIN public.stores s ON s.id = sup.store_id;
        """
    )

    # 2. Enriched purchase orders view with SKU name/category and computed line_total
    op.execute(
        """
        CREATE VIEW analytics.v_purchase_orders_enriched
        WITH (security_invoker = true) AS
        SELECT
            po.id,
            s.organization_id,
            po.store_id,
            s.code AS store_code,
            po.po_number,
            po.supplier_id,
            sup.supplier_code,
            sup.name AS supplier_name,
            po.sku_id,
            k.sku_code,
            k.name AS sku_name,
            k.category,
            po.ordered_quantity,
            po.unit_cost,
            (po.ordered_quantity * po.unit_cost) AS line_total,
            po.status,
            po.ordered_at,
            po.expected_delivery_at,
            po.received_at
        FROM public.purchase_orders po
        JOIN public.stores s ON s.id = po.store_id
        JOIN public.suppliers sup ON sup.id = po.supplier_id AND sup.store_id = po.store_id
        JOIN public.skus k ON k.id = po.sku_id AND k.store_id = po.store_id;
        """
    )

    # 3. Pre-aggregated daily sales vs targets (zero fan-out)
    op.execute(
        """
        CREATE VIEW analytics.v_sales_vs_targets
        WITH (security_invoker = true) AS
        WITH daily_sales AS (
            SELECT
                sr.store_id,
                sr.sale_date,
                SUM(sr.quantity)::bigint AS units_sold,
                SUM(sr.total_amount) AS actual_sales
            FROM public.sales_records sr
            GROUP BY sr.store_id, sr.sale_date
        ),
        daily_targets AS (
            SELECT
                st.store_id,
                st.target_date,
                SUM(st.target_amount) AS target_amount
            FROM public.sales_targets st
            GROUP BY st.store_id, st.target_date
        )
        SELECT
            s.organization_id,
            COALESCE(ds.store_id, dt.store_id) AS store_id,
            s.code AS store_code,
            COALESCE(ds.sale_date, dt.target_date) AS sale_date,
            COALESCE(ds.units_sold, 0)::bigint AS units_sold,
            COALESCE(ds.actual_sales, 0::numeric) AS actual_sales,
            COALESCE(dt.target_amount, 0::numeric) AS target_amount,
            (COALESCE(ds.actual_sales, 0::numeric) - COALESCE(dt.target_amount, 0::numeric))
                AS variance_amount,
            CASE
                WHEN COALESCE(dt.target_amount, 0::numeric) = 0::numeric THEN NULL
                ELSE ROUND(
                    (COALESCE(ds.actual_sales, 0::numeric) / dt.target_amount) * 100.0, 2
                )
            END AS attainment_pct
        FROM daily_sales ds
        FULL OUTER JOIN daily_targets dt
            ON dt.store_id = ds.store_id AND dt.target_date = ds.sale_date
        JOIN public.stores s ON s.id = COALESCE(ds.store_id, dt.store_id);
        """
    )

    # 4. Pre-aggregated shift coverage vs requirements gap (zero fan-out, no employee PII)
    op.execute(
        """
        CREATE VIEW analytics.v_shift_coverage_gap
        WITH (security_invoker = true) AS
        WITH scheduled_agg AS (
            SELECT
                es.store_id,
                es.shift_date,
                es.role_required,
                COUNT(*)::bigint AS scheduled_count
            FROM public.employee_shifts es
            WHERE es.status IN ('scheduled', 'completed')
            GROUP BY es.store_id, es.shift_date, es.role_required
        ),
        required_agg AS (
            SELECT
                scr.store_id,
                scr.shift_date,
                scr.role_required,
                SUM(scr.required_count)::bigint AS required_count
            FROM public.shift_coverage_requirements scr
            GROUP BY scr.store_id, scr.shift_date, scr.role_required
        )
        SELECT
            s.organization_id,
            COALESCE(sa.store_id, ra.store_id) AS store_id,
            s.code AS store_code,
            COALESCE(sa.shift_date, ra.shift_date) AS shift_date,
            COALESCE(sa.role_required, ra.role_required) AS role_required,
            COALESCE(sa.scheduled_count, 0)::bigint AS scheduled_count,
            COALESCE(ra.required_count, 0)::bigint AS required_count,
            (COALESCE(sa.scheduled_count, 0)::bigint - COALESCE(ra.required_count, 0)::bigint)
                AS gap_count
        FROM scheduled_agg sa
        FULL OUTER JOIN required_agg ra
            ON ra.store_id = sa.store_id
           AND ra.shift_date = sa.shift_date
           AND ra.role_required = sa.role_required
        JOIN public.stores s ON s.id = COALESCE(sa.store_id, ra.store_id);
        """
    )

    op.execute(
        """
        GRANT SELECT ON
            analytics.v_suppliers,
            analytics.v_purchase_orders_enriched,
            analytics.v_sales_vs_targets,
            analytics.v_shift_coverage_gap
        TO analytics_readonly;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        REVOKE SELECT ON
            analytics.v_suppliers,
            analytics.v_purchase_orders_enriched,
            analytics.v_sales_vs_targets,
            analytics.v_shift_coverage_gap
        FROM analytics_readonly;

        DROP VIEW IF EXISTS analytics.v_shift_coverage_gap;
        DROP VIEW IF EXISTS analytics.v_sales_vs_targets;
        DROP VIEW IF EXISTS analytics.v_purchase_orders_enriched;
        DROP VIEW IF EXISTS analytics.v_suppliers;

        REVOKE SELECT (lead_time_days, is_active) ON public.suppliers FROM analytics_readonly;
        """
    )


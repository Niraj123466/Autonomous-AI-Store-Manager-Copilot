"""Add curated Milestone 1 analytics views and simulated-clock sales/inventory function.

Revision ID: 0019_copilot_analytics_views
Revises: 0018_workflow_scheduler_ctx
Create Date: 2026-12-28 10:00:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0019_copilot_analytics_views"
down_revision: str | Sequence[str] | None = "0018_workflow_scheduler_ctx"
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

    # 1. Extend existing v_inventory_health with warehouse_name & computed available_quantity
    # (appended at end to preserve existing column order).
    op.execute(
        """
        GRANT SELECT (name) ON public.warehouses TO analytics_readonly;

        CREATE OR REPLACE VIEW analytics.v_inventory_health
        WITH (security_invoker = true) AS
        SELECT
            ib.id,
            s.organization_id,
            ib.store_id,
            s.code AS store_code,
            ib.warehouse_id,
            w.code AS warehouse_code,
            w.warehouse_type,
            ib.sku_id,
            k.sku_code,
            k.name AS sku_name,
            k.category,
            k.reorder_level,
            ib.backroom_quantity,
            ib.shelf_quantity,
            ib.reserved_quantity,
            ib.updated_at,
            w.name AS warehouse_name,
            (ib.backroom_quantity + ib.shelf_quantity - ib.reserved_quantity)
                AS available_quantity
        FROM public.inventory_balances ib
        JOIN public.stores s ON s.id = ib.store_id
        JOIN public.warehouses w ON w.id = ib.warehouse_id AND w.store_id = ib.store_id
        JOIN public.skus k ON k.id = ib.sku_id AND k.store_id = ib.store_id;
        """
    )

    # 2. Additional curated privacy-reviewed views (all WITH (security_invoker = true))
    op.execute(
        """
        CREATE VIEW analytics.v_sales_targets
        WITH (security_invoker = true) AS
        SELECT
            st.id,
            s.organization_id,
            st.store_id,
            s.code AS store_code,
            st.target_date,
            st.target_amount
        FROM public.sales_targets st
        JOIN public.stores s ON s.id = st.store_id;

        CREATE VIEW analytics.v_pos_transaction_items
        WITH (security_invoker = true) AS
        SELECT
            pti.id,
            s.organization_id,
            pti.store_id,
            s.code AS store_code,
            pti.transaction_id,
            pt.occurred_at,
            pt.transaction_type,
            pti.sku_id,
            k.sku_code,
            k.category,
            pti.quantity,
            pti.unit_price,
            pti.line_total
        FROM public.pos_transaction_items pti
        JOIN public.pos_transactions pt
            ON pt.id = pti.transaction_id AND pt.store_id = pti.store_id
        JOIN public.stores s ON s.id = pti.store_id
        JOIN public.skus k ON k.id = pti.sku_id AND k.store_id = pti.store_id;

        CREATE VIEW analytics.v_stock_movements
        WITH (security_invoker = true) AS
        SELECT
            sm.id,
            s.organization_id,
            sm.store_id,
            s.code AS store_code,
            sm.sku_id,
            k.sku_code,
            k.category,
            sm.from_warehouse_id,
            sm.to_warehouse_id,
            sm.movement_type,
            sm.quantity_delta,
            sm.occurred_at
        FROM public.stock_movements sm
        JOIN public.stores s ON s.id = sm.store_id
        JOIN public.skus k ON k.id = sm.sku_id AND k.store_id = sm.store_id;

        CREATE VIEW analytics.v_purchase_requisitions
        WITH (security_invoker = true) AS
        SELECT
            pr.id,
            s.organization_id,
            pr.store_id,
            s.code AS store_code,
            pr.requisition_ref,
            pr.sku_id,
            k.sku_code,
            pr.supplier_id,
            sup.supplier_code,
            pr.requested_quantity,
            pr.status,
            pr.requested_at,
            pr.updated_at
        FROM public.purchase_requisitions pr
        JOIN public.stores s ON s.id = pr.store_id
        JOIN public.skus k ON k.id = pr.sku_id AND k.store_id = pr.store_id
        JOIN public.suppliers sup
            ON sup.id = pr.supplier_id AND sup.store_id = pr.store_id;

        CREATE VIEW analytics.v_transfer_requests
        WITH (security_invoker = true) AS
        SELECT
            tr.id,
            s.organization_id,
            tr.store_id,
            s.code AS store_code,
            tr.transfer_ref,
            tr.from_warehouse_id,
            tr.to_warehouse_id,
            tr.sku_id,
            k.sku_code,
            tr.requested_quantity,
            tr.status,
            tr.created_at,
            tr.updated_at
        FROM public.transfer_requests tr
        JOIN public.stores s ON s.id = tr.store_id
        JOIN public.skus k ON k.id = tr.sku_id AND k.store_id = tr.store_id;

        -- Aggregation-only staff-adjacent / confidential views (no PII, refs, or exact timestamps)
        CREATE VIEW analytics.v_operational_tasks
        WITH (security_invoker = true) AS
        SELECT
            ot.id,
            s.organization_id,
            ot.store_id,
            s.code AS store_code,
            ot.priority,
            ot.status,
            ot.escalation_level,
            CAST(ot.due_at AS date) AS due_date,
            CAST(ot.created_at AS date) AS created_date
        FROM public.operational_tasks ot
        JOIN public.stores s ON s.id = ot.store_id;

        CREATE VIEW analytics.v_customer_complaints
        WITH (security_invoker = true) AS
        SELECT
            cc.id,
            s.organization_id,
            cc.store_id,
            s.code AS store_code,
            cc.category,
            cc.severity,
            CAST(cc.reported_at AS date) AS reported_date
        FROM public.customer_complaints cc
        JOIN public.stores s ON s.id = cc.store_id;

        CREATE VIEW analytics.v_service_tickets
        WITH (security_invoker = true) AS
        SELECT
            st.id,
            s.organization_id,
            st.store_id,
            s.code AS store_code,
            st.priority,
            st.status,
            st.assigned_queue,
            CAST(st.created_at AS date) AS created_date,
            CAST(st.sla_due_at AS date) AS sla_due_date
        FROM public.service_tickets st
        JOIN public.stores s ON s.id = st.store_id;

        CREATE VIEW analytics.v_shift_coverage_requirements
        WITH (security_invoker = true) AS
        SELECT
            scr.id,
            s.organization_id,
            scr.store_id,
            s.code AS store_code,
            scr.shift_date,
            scr.window_start,
            scr.window_end,
            scr.role_required,
            scr.required_count
        FROM public.shift_coverage_requirements scr
        JOIN public.stores s ON s.id = scr.store_id;
        """
    )

    # 3. Simulated-clock-aware sales + inventory function (zero CURRENT_DATE, zero fan-out)
    op.execute(
        """
        CREATE OR REPLACE FUNCTION analytics.fn_sales_inventory_window(
            p_start_date date,
            p_end_date date
        )
        RETURNS TABLE (
            organization_id uuid,
            store_id uuid,
            store_code varchar,
            sku_id uuid,
            sku_code varchar,
            sku_name varchar,
            category varchar,
            unit_price numeric,
            reorder_level integer,
            on_hand_quantity bigint,
            reserved_quantity bigint,
            available_quantity bigint,
            total_units_sold bigint,
            total_revenue numeric,
            last_sale_date date
        )
        LANGUAGE sql
        STABLE
        SECURITY INVOKER
        SET search_path = pg_catalog, public, analytics
        AS $$
            WITH inv_agg AS (
                SELECT
                    ib.store_id,
                    ib.sku_id,
                    SUM(ib.backroom_quantity + ib.shelf_quantity)::bigint AS on_hand_quantity,
                    SUM(ib.reserved_quantity)::bigint AS reserved_quantity,
                    SUM(ib.backroom_quantity + ib.shelf_quantity - ib.reserved_quantity)::bigint
                        AS available_quantity
                FROM public.inventory_balances ib
                GROUP BY ib.store_id, ib.sku_id
            ),
            sales_agg AS (
                SELECT
                    sr.store_id,
                    sr.sku_id,
                    SUM(sr.quantity)::bigint AS total_units_sold,
                    SUM(sr.total_amount) AS total_revenue,
                    MAX(sr.sale_date) AS last_sale_date
                FROM public.sales_records sr
                WHERE sr.sale_date >= p_start_date
                  AND sr.sale_date <= p_end_date
                GROUP BY sr.store_id, sr.sku_id
            )
            SELECT
                s.organization_id,
                k.store_id,
                s.code AS store_code,
                k.id AS sku_id,
                k.sku_code,
                k.name AS sku_name,
                k.category,
                k.unit_price,
                k.reorder_level,
                COALESCE(ia.on_hand_quantity, 0)::bigint AS on_hand_quantity,
                COALESCE(ia.reserved_quantity, 0)::bigint AS reserved_quantity,
                COALESCE(ia.available_quantity, 0)::bigint AS available_quantity,
                COALESCE(sa.total_units_sold, 0)::bigint AS total_units_sold,
                COALESCE(sa.total_revenue, 0::numeric) AS total_revenue,
                sa.last_sale_date
            FROM public.skus k
            JOIN public.stores s ON s.id = k.store_id
            LEFT JOIN inv_agg ia ON ia.store_id = k.store_id AND ia.sku_id = k.id
            LEFT JOIN sales_agg sa ON sa.store_id = k.store_id AND sa.sku_id = k.id;
        $$;

        REVOKE ALL ON FUNCTION analytics.fn_sales_inventory_window(date, date) FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION analytics.fn_sales_inventory_window(date, date)
            TO analytics_readonly;
        """
    )

    # 4. Least-privilege column-level SELECT grants on approved columns only
    op.execute(
        """
        GRANT SELECT (id, store_id, target_date, target_amount)
            ON public.sales_targets TO analytics_readonly;
        GRANT SELECT (id, transaction_id, store_id, sku_id, quantity, unit_price, line_total)
            ON public.pos_transaction_items TO analytics_readonly;
        GRANT SELECT (
            id, store_id, sku_id, from_warehouse_id, to_warehouse_id,
            movement_type, quantity_delta, occurred_at
        ) ON public.stock_movements TO analytics_readonly;
        GRANT SELECT (
            id, store_id, requisition_ref, sku_id, supplier_id,
            requested_quantity, status, requested_at, updated_at
        ) ON public.purchase_requisitions TO analytics_readonly;
        GRANT SELECT (
            id, store_id, transfer_ref, from_warehouse_id, to_warehouse_id,
            sku_id, requested_quantity, status, created_at, updated_at
        ) ON public.transfer_requests TO analytics_readonly;
        GRANT SELECT (id, store_id, priority, status, due_at, escalation_level, created_at)
            ON public.operational_tasks TO analytics_readonly;
        GRANT SELECT (id, store_id, category, severity, reported_at)
            ON public.customer_complaints TO analytics_readonly;
        GRANT SELECT (
            id, store_id, priority, status, assigned_queue, sla_due_at, created_at
        ) ON public.service_tickets TO analytics_readonly;
        GRANT SELECT (
            id, store_id, shift_date, window_start, window_end, role_required, required_count
        ) ON public.shift_coverage_requirements TO analytics_readonly;

        GRANT SELECT ON
            analytics.v_sales_targets,
            analytics.v_pos_transaction_items,
            analytics.v_stock_movements,
            analytics.v_purchase_requisitions,
            analytics.v_transfer_requests,
            analytics.v_operational_tasks,
            analytics.v_customer_complaints,
            analytics.v_service_tickets,
            analytics.v_shift_coverage_requirements
        TO analytics_readonly;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        REVOKE EXECUTE ON FUNCTION analytics.fn_sales_inventory_window(date, date)
            FROM analytics_readonly;
        DROP FUNCTION IF EXISTS analytics.fn_sales_inventory_window(date, date);

        DROP VIEW IF EXISTS analytics.v_shift_coverage_requirements;
        DROP VIEW IF EXISTS analytics.v_service_tickets;
        DROP VIEW IF EXISTS analytics.v_customer_complaints;
        DROP VIEW IF EXISTS analytics.v_operational_tasks;
        DROP VIEW IF EXISTS analytics.v_transfer_requests;
        DROP VIEW IF EXISTS analytics.v_purchase_requisitions;
        DROP VIEW IF EXISTS analytics.v_stock_movements;
        DROP VIEW IF EXISTS analytics.v_pos_transaction_items;
        DROP VIEW IF EXISTS analytics.v_sales_targets;

        REVOKE ALL ON TABLE public.shift_coverage_requirements FROM analytics_readonly;
        REVOKE ALL ON TABLE public.service_tickets FROM analytics_readonly;
        REVOKE ALL ON TABLE public.customer_complaints FROM analytics_readonly;
        REVOKE ALL ON TABLE public.operational_tasks FROM analytics_readonly;
        REVOKE ALL ON TABLE public.transfer_requests FROM analytics_readonly;
        REVOKE ALL ON TABLE public.purchase_requisitions FROM analytics_readonly;
        REVOKE ALL ON TABLE public.stock_movements FROM analytics_readonly;
        REVOKE ALL ON TABLE public.pos_transaction_items FROM analytics_readonly;
        REVOKE ALL ON TABLE public.sales_targets FROM analytics_readonly;

        DROP VIEW IF EXISTS analytics.v_inventory_health;
        CREATE VIEW analytics.v_inventory_health
        WITH (security_invoker = true) AS
        SELECT
            ib.id,
            s.organization_id,
            ib.store_id,
            s.code AS store_code,
            ib.warehouse_id,
            w.code AS warehouse_code,
            w.warehouse_type,
            ib.sku_id,
            k.sku_code,
            k.name AS sku_name,
            k.category,
            k.reorder_level,
            ib.backroom_quantity,
            ib.shelf_quantity,
            ib.reserved_quantity,
            ib.updated_at
        FROM public.inventory_balances ib
        JOIN public.stores s ON s.id = ib.store_id
        JOIN public.warehouses w ON w.id = ib.warehouse_id AND w.store_id = ib.store_id
        JOIN public.skus k ON k.id = ib.sku_id AND k.store_id = ib.store_id;
        GRANT SELECT ON analytics.v_inventory_health TO analytics_readonly;
        REVOKE SELECT (name) ON public.warehouses FROM analytics_readonly;
        """
    )


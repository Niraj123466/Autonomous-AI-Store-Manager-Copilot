"""Create analytics_tickets, ticket functions, and security_invoker analytics views.

Revision ID: 0012_analytics_isolation
Revises: 0011_enable_rls_and_policies
Create Date: 2026-12-20 11:45:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0012_analytics_isolation"
down_revision: str | Sequence[str] | None = "0011_enable_rls_and_policies"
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

    op.execute("CREATE SCHEMA IF NOT EXISTS analytics;")
    op.execute("REVOKE ALL ON SCHEMA analytics FROM PUBLIC;")

    # 1. Hash-only single-use 30-second analytics tickets
    op.execute(
        """
        CREATE TABLE security_ctx.analytics_tickets (
            ticket_hash TEXT PRIMARY KEY,
            organization_id UUID NOT NULL,
            store_id UUID NULL,
            actor_role TEXT NOT NULL,
            scope_mode TEXT NOT NULL,
            actor_user_id UUID NOT NULL,
            expires_at TIMESTAMPTZ NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        );
        REVOKE ALL ON TABLE security_ctx.analytics_tickets FROM PUBLIC;
        """
    )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION security_ctx.issue_analytics_ticket(
            p_ticket_hash text,
            p_organization_id uuid,
            p_store_id uuid,
            p_actor_role text,
            p_scope_mode text,
            p_actor_user_id uuid
        )
        RETURNS void
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, security_ctx
        AS $$
        BEGIN
            IF p_ticket_hash IS NULL OR p_ticket_hash !~ '^[0-9a-f]{64}$' THEN
                RAISE EXCEPTION 'security_ctx: invalid analytics ticket hash format';
            END IF;
            IF p_organization_id IS NULL OR p_actor_user_id IS NULL THEN
                RAISE EXCEPTION 'security_ctx: organization_id and actor_user_id are required';
            END IF;
            IF p_scope_mode NOT IN ('store', 'org_wide') THEN
                RAISE EXCEPTION 'security_ctx: invalid scope_mode';
            END IF;
            IF p_actor_role NOT IN ('Administrator', 'Manager') THEN
                RAISE EXCEPTION 'security_ctx: invalid actor_role for analytics ticket';
            END IF;

            IF NOT EXISTS (
                SELECT 1 FROM public.organizations o WHERE o.id = p_organization_id
            ) THEN
                RAISE EXCEPTION 'security_ctx: unknown organization_id';
            END IF;

            IF p_store_id IS NOT NULL AND NOT EXISTS (
                SELECT 1 FROM public.stores s
                WHERE s.id = p_store_id
                  AND s.organization_id = p_organization_id
                  AND s.is_active = true
            ) THEN
                RAISE EXCEPTION 'security_ctx: invalid or inactive store_id';
            END IF;

            IF p_actor_role = 'Manager' THEN
                IF p_scope_mode <> 'store' OR p_store_id IS NULL THEN
                    RAISE EXCEPTION 'security_ctx: Manager analytics requires store scope';
                END IF;
                IF NOT EXISTS (
                    SELECT 1 FROM public.users u
                    WHERE u.id = p_actor_user_id
                      AND u.organization_id = p_organization_id
                      AND u.store_id = p_store_id
                      AND u.role = 'Manager'
                      AND u.is_active = true
                ) THEN
                    RAISE EXCEPTION 'security_ctx: unauthorized Manager for analytics ticket';
                END IF;
            ELSE
                IF p_scope_mode = 'org_wide' AND p_store_id IS NOT NULL THEN
                    RAISE EXCEPTION 'security_ctx: org_wide analytics requires NULL store_id';
                END IF;
                IF p_scope_mode = 'store' AND p_store_id IS NULL THEN
                    RAISE EXCEPTION 'security_ctx: store analytics requires store_id';
                END IF;
                IF NOT EXISTS (
                    SELECT 1 FROM public.users u
                    WHERE u.id = p_actor_user_id
                      AND u.organization_id = p_organization_id
                      AND u.role = 'Administrator'
                      AND u.is_active = true
                ) THEN
                    RAISE EXCEPTION 'security_ctx: unauthorized Administrator for analytics ticket';
                END IF;
            END IF;

            DELETE FROM security_ctx.analytics_tickets WHERE expires_at <= now();

            INSERT INTO security_ctx.analytics_tickets (
                ticket_hash, organization_id, store_id,
                actor_role, scope_mode, actor_user_id, expires_at
            ) VALUES (
                p_ticket_hash, p_organization_id, p_store_id,
                p_actor_role, p_scope_mode, p_actor_user_id, now() + interval '30 seconds'
            );
        END;
        $$;

        CREATE OR REPLACE FUNCTION security_ctx.claim_analytics_ticket(p_ticket_hash text)
        RETURNS void
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, security_ctx
        AS $$
        DECLARE
            v_ticket security_ctx.analytics_tickets%ROWTYPE;
            v_pid integer := pg_backend_pid();
            v_txid xid8 := pg_current_xact_id();
            v_existing security_ctx.active_contexts%ROWTYPE;
        BEGIN
            IF p_ticket_hash IS NULL OR p_ticket_hash !~ '^[0-9a-f]{64}$' THEN
                RAISE EXCEPTION 'security_ctx: invalid analytics ticket';
            END IF;

            DELETE FROM security_ctx.analytics_tickets t
            WHERE t.ticket_hash = p_ticket_hash
              AND t.expires_at > now()
            RETURNING * INTO v_ticket;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'security_ctx: invalid, expired, or already-used analytics ticket';
            END IF;

            SELECT * INTO v_existing
            FROM security_ctx.active_contexts ac
            WHERE ac.backend_pid = v_pid AND ac.txid = v_txid;

            IF FOUND THEN
                RAISE EXCEPTION 'security_ctx context is immutable within a transaction';
            END IF;

            INSERT INTO security_ctx.active_contexts (
                backend_pid, txid, organization_id, store_id,
                actor_role, scope_mode, actor_user_id, job_id
            ) VALUES (
                v_pid, v_txid, v_ticket.organization_id, v_ticket.store_id,
                v_ticket.actor_role, v_ticket.scope_mode, v_ticket.actor_user_id, NULL
            );
        END;
        $$;
        """
    )

    # 2. Seven curated analytics views with security_invoker = true
    op.execute(
        """
        CREATE VIEW analytics.v_daily_sales
        WITH (security_invoker = true) AS
        SELECT
            sr.id,
            s.organization_id,
            sr.store_id,
            s.code AS store_code,
            s.name AS store_name,
            sr.sku_id,
            k.sku_code,
            k.name AS sku_name,
            k.category,
            sr.sale_date,
            sr.quantity,
            sr.total_amount
        FROM public.sales_records sr
        JOIN public.stores s ON s.id = sr.store_id
        JOIN public.skus k ON k.id = sr.sku_id AND k.store_id = sr.store_id;

        CREATE VIEW analytics.v_pos_transactions
        WITH (security_invoker = true) AS
        SELECT
            pt.id,
            s.organization_id,
            pt.store_id,
            s.code AS store_code,
            pt.transaction_ref,
            pt.transaction_type,
            pt.occurred_at,
            pt.total_amount
        FROM public.pos_transactions pt
        JOIN public.stores s ON s.id = pt.store_id;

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

        CREATE VIEW analytics.v_sku_catalog
        WITH (security_invoker = true) AS
        SELECT
            k.id,
            s.organization_id,
            k.store_id,
            s.code AS store_code,
            k.sku_code,
            k.name,
            k.category,
            k.unit_price,
            k.reorder_level
        FROM public.skus k
        JOIN public.stores s ON s.id = k.store_id;

        CREATE VIEW analytics.v_purchase_orders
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
            po.ordered_quantity,
            po.unit_cost,
            po.status,
            po.ordered_at,
            po.expected_delivery_at,
            po.received_at
        FROM public.purchase_orders po
        JOIN public.stores s ON s.id = po.store_id
        JOIN public.suppliers sup ON sup.id = po.supplier_id AND sup.store_id = po.store_id
        JOIN public.skus k ON k.id = po.sku_id AND k.store_id = po.store_id;

        CREATE VIEW analytics.v_shift_coverage
        WITH (security_invoker = true) AS
        SELECT
            es.id,
            s.organization_id,
            es.store_id,
            s.code AS store_code,
            es.shift_date,
            es.start_time,
            es.end_time,
            es.role_required,
            es.status
        FROM public.employee_shifts es
        JOIN public.stores s ON s.id = es.store_id;

        CREATE VIEW analytics.v_monitoring_findings
        WITH (security_invoker = true) AS
        SELECT
            mf.id,
            mf.organization_id,
            mf.store_id,
            s.code AS store_code,
            mf.activity_id,
            mf.severity,
            mf.status,
            mf.title,
            mf.first_detected_at,
            mf.last_observed_at,
            mf.resolved_at
        FROM public.monitoring_findings mf
        JOIN public.stores s ON s.id = mf.store_id;
        """
    )

    # 3. Least-privilege grants for analytics_readonly (column-level SELECT on safe columns only)
    op.execute(
        """
        REVOKE ALL ON ALL TABLES IN SCHEMA public FROM analytics_readonly;
        REVOKE ALL ON ALL FUNCTIONS IN SCHEMA security_ctx FROM analytics_readonly;
        REVOKE ALL ON FUNCTION security_ctx.issue_analytics_ticket(
            text, uuid, uuid, text, text, uuid
        ) FROM PUBLIC;
        REVOKE ALL ON FUNCTION security_ctx.claim_analytics_ticket(text) FROM PUBLIC;

        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_runtime') THEN
                GRANT EXECUTE ON FUNCTION security_ctx.issue_analytics_ticket(
                    text, uuid, uuid, text, text, uuid
                ) TO app_runtime;
            END IF;
        END
        $$;

        GRANT USAGE ON SCHEMA analytics TO analytics_readonly;
        GRANT USAGE ON SCHEMA security_ctx TO analytics_readonly;
        GRANT EXECUTE ON FUNCTION
            security_ctx.claim_analytics_ticket(text),
            security_ctx.current_org_id(),
            security_ctx.current_store_id(),
            security_ctx.current_role(),
            security_ctx.current_scope_mode()
        TO analytics_readonly;

        GRANT SELECT (id, organization_id, code, name) ON public.stores TO analytics_readonly;
        GRANT SELECT (id, store_id, sku_code, name, category, unit_price, reorder_level)
            ON public.skus TO analytics_readonly;
        GRANT SELECT (id, store_id, sku_id, sale_date, quantity, total_amount)
            ON public.sales_records TO analytics_readonly;
        GRANT SELECT (id, store_id, transaction_ref, transaction_type, occurred_at, total_amount)
            ON public.pos_transactions TO analytics_readonly;
        GRANT SELECT (id, store_id, code, warehouse_type)
            ON public.warehouses TO analytics_readonly;
        GRANT SELECT (
            id, store_id, warehouse_id, sku_id, backroom_quantity,
            shelf_quantity, reserved_quantity, updated_at
        ) ON public.inventory_balances TO analytics_readonly;
        GRANT SELECT (id, store_id, supplier_code, name)
            ON public.suppliers TO analytics_readonly;
        GRANT SELECT (
            id, store_id, po_number, supplier_id, sku_id, ordered_quantity,
            unit_cost, status, ordered_at, expected_delivery_at, received_at
        ) ON public.purchase_orders TO analytics_readonly;
        GRANT SELECT (id, store_id, shift_date, start_time, end_time, role_required, status)
            ON public.employee_shifts TO analytics_readonly;
        GRANT SELECT (
            id, organization_id, store_id, activity_id, severity, status,
            title, first_detected_at, last_observed_at, resolved_at
        ) ON public.monitoring_findings TO analytics_readonly;

        GRANT SELECT ON
            analytics.v_daily_sales,
            analytics.v_pos_transactions,
            analytics.v_inventory_health,
            analytics.v_sku_catalog,
            analytics.v_purchase_orders,
            analytics.v_shift_coverage,
            analytics.v_monitoring_findings
        TO analytics_readonly;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        REVOKE ALL ON ALL TABLES IN SCHEMA analytics FROM analytics_readonly;
        REVOKE ALL ON ALL TABLES IN SCHEMA public FROM analytics_readonly;
        REVOKE ALL ON ALL FUNCTIONS IN SCHEMA security_ctx FROM analytics_readonly;
        REVOKE USAGE ON SCHEMA analytics FROM analytics_readonly;
        REVOKE USAGE ON SCHEMA security_ctx FROM analytics_readonly;
        """
    )
    op.execute("DROP VIEW IF EXISTS analytics.v_monitoring_findings;")
    op.execute("DROP VIEW IF EXISTS analytics.v_shift_coverage;")
    op.execute("DROP VIEW IF EXISTS analytics.v_purchase_orders;")
    op.execute("DROP VIEW IF EXISTS analytics.v_sku_catalog;")
    op.execute("DROP VIEW IF EXISTS analytics.v_inventory_health;")
    op.execute("DROP VIEW IF EXISTS analytics.v_pos_transactions;")
    op.execute("DROP VIEW IF EXISTS analytics.v_daily_sales;")
    op.execute("DROP SCHEMA IF EXISTS analytics;")
    op.execute("DROP FUNCTION IF EXISTS security_ctx.claim_analytics_ticket(text);")
    op.execute(
        "DROP FUNCTION IF EXISTS "
        "security_ctx.issue_analytics_ticket(text, uuid, uuid, text, text, uuid);"
    )
    op.execute("DROP TABLE IF EXISTS security_ctx.analytics_tickets;")


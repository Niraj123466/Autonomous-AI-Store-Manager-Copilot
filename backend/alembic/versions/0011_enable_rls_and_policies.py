"""Enable and FORCE Row-Level Security with tenant isolation policies.

Revision ID: 0011_enable_rls_and_policies
Revises: 0010_security_ctx_remediation
Create Date: 2026-12-20 11:36:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0011_enable_rls_and_policies"
down_revision: str | Sequence[str] | None = "0010_security_ctx_remediation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ORG_STORE_TABLES: tuple[str, ...] = (
    "h_approval_requests",
    "monitoring_states",
    "monitoring_runs",
    "monitoring_findings",
    "autonomous_execution_states",
    "autonomous_execution_jobs",
    "simulated_notifications",
    "store_memories",
)

_STORE_ONLY_TABLES: tuple[str, ...] = (
    "warehouses",
    "skus",
    "employees",
    "sales_records",
    "pos_transactions",
    "pos_transaction_items",
    "sales_targets",
    "suppliers",
    "purchase_requisitions",
    "purchase_orders",
    "inventory_balances",
    "stock_movements",
    "transfer_requests",
    "employee_shifts",
    "employee_availability",
    "shift_coverage_requirements",
    "operational_tasks",
    "customer_complaints",
    "service_tickets",
    "simulated_clocks",
    "simulated_events",
)

_SHARED_ORG_OR_STORE_TABLES: tuple[str, ...] = (
    "policy_records",
    "mcp_servers",
    "mcp_tools",
)

_ADMIN_ORG_OR_STORE_TABLES: tuple[str, ...] = (
    "conversations",
    "action_proposals",
)


def _enable_force_rls(table: str) -> None:
    op.execute(f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY;")
    op.execute(f"ALTER TABLE public.{table} FORCE ROW LEVEL SECURITY;")


def _disable_rls(table: str) -> None:
    op.execute(f"DROP POLICY IF EXISTS rls_tenant_isolation ON public.{table};")
    op.execute(f"DROP POLICY IF EXISTS rls_tenant_select ON public.{table};")
    op.execute(f"DROP POLICY IF EXISTS rls_tenant_insert ON public.{table};")
    op.execute(f"DROP POLICY IF EXISTS rls_tenant_write ON public.{table};")
    op.execute(f"ALTER TABLE public.{table} NO FORCE ROW LEVEL SECURITY;")
    op.execute(f"ALTER TABLE public.{table} DISABLE ROW LEVEL SECURITY;")


def upgrade() -> None:
    # 1. users (pre-context access via security_ctx.authenticate_* only)
    op.execute(
        """
        CREATE POLICY rls_tenant_select ON public.users
        FOR SELECT
        USING (
            organization_id = security_ctx.current_org_id()
            AND (
                (
                    security_ctx.current_role() = 'Administrator'
                    AND security_ctx.current_scope_mode() = 'org_wide'
                )
                OR store_id = security_ctx.current_store_id()
            )
        );
        CREATE POLICY rls_tenant_write ON public.users
        FOR ALL
        USING (
            organization_id = security_ctx.current_org_id()
            AND security_ctx.current_role() = 'Administrator'
        )
        WITH CHECK (
            organization_id = security_ctx.current_org_id()
            AND security_ctx.current_role() = 'Administrator'
        );
        """
    )
    _enable_force_rls("users")

    # 2. stores
    op.execute(
        """
        CREATE POLICY rls_tenant_isolation ON public.stores
        FOR ALL
        USING (
            organization_id = security_ctx.current_org_id()
            AND (
                security_ctx.current_scope_mode() = 'org_wide'
                OR id = security_ctx.current_store_id()
            )
        )
        WITH CHECK (
            organization_id = security_ctx.current_org_id()
            AND (
                security_ctx.current_scope_mode() = 'org_wide'
                OR id = security_ctx.current_store_id()
            )
        );
        """
    )
    _enable_force_rls("stores")

    # 3. Shared org-or-store tables (org-wide rows readable by store actors, writable by Admin/sync)
    for table in _SHARED_ORG_OR_STORE_TABLES:
        op.execute(
            f"""
            CREATE POLICY rls_tenant_select ON public.{table}
            FOR SELECT
            USING (
                organization_id = security_ctx.current_org_id()
                AND (
                    security_ctx.current_scope_mode() = 'org_wide'
                    OR store_id IS NULL
                    OR store_id = security_ctx.current_store_id()
                )
            );
            CREATE POLICY rls_tenant_write ON public.{table}
            FOR ALL
            USING (
                organization_id = security_ctx.current_org_id()
                AND (
                    (
                        store_id IS NULL
                        AND security_ctx.current_role() IN ('Administrator', 'system_sync')
                    )
                    OR (
                        store_id IS NOT NULL
                        AND (
                            security_ctx.current_scope_mode() = 'org_wide'
                            OR store_id = security_ctx.current_store_id()
                        )
                    )
                )
            )
            WITH CHECK (
                organization_id = security_ctx.current_org_id()
                AND (
                    (
                        store_id IS NULL
                        AND security_ctx.current_role() IN ('Administrator', 'system_sync')
                    )
                    OR (
                        store_id IS NOT NULL
                        AND (
                            security_ctx.current_scope_mode() = 'org_wide'
                            OR store_id = security_ctx.current_store_id()
                        )
                    )
                )
            );
            """
        )
        _enable_force_rls(table)

    # 4. conversations & action_proposals
    for table in _ADMIN_ORG_OR_STORE_TABLES:
        op.execute(
            f"""
            CREATE POLICY rls_tenant_isolation ON public.{table}
            FOR ALL
            USING (
                organization_id = security_ctx.current_org_id()
                AND (
                    (store_id IS NULL AND security_ctx.current_role() = 'Administrator')
                    OR (
                        store_id IS NOT NULL
                        AND (
                            security_ctx.current_scope_mode() = 'org_wide'
                            OR store_id = security_ctx.current_store_id()
                        )
                    )
                )
            )
            WITH CHECK (
                organization_id = security_ctx.current_org_id()
                AND (
                    (store_id IS NULL AND security_ctx.current_role() = 'Administrator')
                    OR (
                        store_id IS NOT NULL
                        AND (
                            security_ctx.current_scope_mode() = 'org_wide'
                            OR store_id = security_ctx.current_store_id()
                        )
                    )
                )
            );
            """
        )
        _enable_force_rls(table)

    # 5. conversation_messages (scoped via parent conversation)
    op.execute(
        """
        CREATE POLICY rls_tenant_isolation ON public.conversation_messages
        FOR ALL
        USING (
            EXISTS (
                SELECT 1 FROM public.conversations c
                WHERE c.id = conversation_id
                  AND c.organization_id = security_ctx.current_org_id()
                  AND (
                      (c.store_id IS NULL AND security_ctx.current_role() = 'Administrator')
                      OR (
                          c.store_id IS NOT NULL
                          AND (
                              security_ctx.current_scope_mode() = 'org_wide'
                              OR c.store_id = security_ctx.current_store_id()
                          )
                      )
                  )
            )
        )
        WITH CHECK (
            EXISTS (
                SELECT 1 FROM public.conversations c
                WHERE c.id = conversation_id
                  AND c.organization_id = security_ctx.current_org_id()
                  AND (
                      (c.store_id IS NULL AND security_ctx.current_role() = 'Administrator')
                      OR (
                          c.store_id IS NOT NULL
                          AND (
                              security_ctx.current_scope_mode() = 'org_wide'
                              OR c.store_id = security_ctx.current_store_id()
                          )
                      )
                  )
            )
        );
        """
    )
    _enable_force_rls("conversation_messages")

    # 6. audit_logs (append-only; pre-auth NULL-org failures use SECURITY DEFINER helper)
    op.execute(
        """
        CREATE POLICY rls_tenant_select ON public.audit_logs
        FOR SELECT
        USING (
            organization_id = security_ctx.current_org_id()
            AND (
                security_ctx.current_scope_mode() = 'org_wide'
                OR store_id = security_ctx.current_store_id()
            )
        );
        CREATE POLICY rls_tenant_insert ON public.audit_logs
        FOR INSERT
        WITH CHECK (
            organization_id = security_ctx.current_org_id()
            AND (
                security_ctx.current_scope_mode() = 'org_wide'
                OR store_id IS NULL
                OR store_id = security_ctx.current_store_id()
            )
        );
        """
    )
    _enable_force_rls("audit_logs")

    # 7. Org + store governance/execution tables
    for table in _ORG_STORE_TABLES:
        op.execute(
            f"""
            CREATE POLICY rls_tenant_isolation ON public.{table}
            FOR ALL
            USING (
                organization_id = security_ctx.current_org_id()
                AND (
                    security_ctx.current_scope_mode() = 'org_wide'
                    OR store_id = security_ctx.current_store_id()
                )
            )
            WITH CHECK (
                organization_id = security_ctx.current_org_id()
                AND (
                    security_ctx.current_scope_mode() = 'org_wide'
                    OR store_id = security_ctx.current_store_id()
                )
            );
            """
        )
        _enable_force_rls(table)

    # 8. Strictly store-scoped operational & reference tables
    for table in _STORE_ONLY_TABLES:
        op.execute(
            f"""
            CREATE POLICY rls_tenant_isolation ON public.{table}
            FOR ALL
            USING (
                EXISTS (
                    SELECT 1 FROM public.stores s
                    WHERE s.id = store_id
                      AND s.organization_id = security_ctx.current_org_id()
                      AND (
                          security_ctx.current_scope_mode() = 'org_wide'
                          OR s.id = security_ctx.current_store_id()
                      )
                )
            )
            WITH CHECK (
                EXISTS (
                    SELECT 1 FROM public.stores s
                    WHERE s.id = store_id
                      AND s.organization_id = security_ctx.current_org_id()
                      AND (
                          security_ctx.current_scope_mode() = 'org_wide'
                          OR s.id = security_ctx.current_store_id()
                      )
                )
            );
            """
        )
        _enable_force_rls(table)


def downgrade() -> None:
    for table in reversed(_STORE_ONLY_TABLES):
        _disable_rls(table)
    for table in reversed(_ORG_STORE_TABLES):
        _disable_rls(table)
    _disable_rls("audit_logs")
    _disable_rls("conversation_messages")
    for table in reversed(_ADMIN_ORG_OR_STORE_TABLES):
        _disable_rls(table)
    for table in reversed(_SHARED_ORG_OR_STORE_TABLES):
        _disable_rls(table)
    _disable_rls("stores")
    _disable_rls("users")

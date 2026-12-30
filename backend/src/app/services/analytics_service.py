"""Isolated read-only analytics service using pooled analytics_readonly engine and tickets."""

import contextlib
import logging
import time
import uuid
from datetime import date, timedelta
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.core.deps import AuthenticatedContext
from app.db import security_context
from app.db.session import get_analytics_session_factory
from app.services import audit_service, simulated_clock_service
from app.services.analytics_sql_compiler import CompiledAnalyticsQuery

logger = logging.getLogger(__name__)

ALLOWED_ANALYTICS_VIEWS: frozenset[str] = frozenset(
    {
        "v_daily_sales",
        "v_pos_transactions",
        "v_inventory_health",
        "v_sku_catalog",
        "v_purchase_orders",
        "v_shift_coverage",
        "v_monitoring_findings",
        # Milestone 1 curated views
        "v_sales_targets",
        "v_pos_transaction_items",
        "v_stock_movements",
        "v_purchase_requisitions",
        "v_transfer_requests",
        "v_operational_tasks",
        "v_customer_complaints",
        "v_service_tickets",
        "v_shift_coverage_requirements",
        # Milestone C curated views
        "v_suppliers",
        "v_purchase_orders_enriched",
        "v_sales_vs_targets",
        "v_shift_coverage_gap",
    }
)

# Aggregation-only datasets requiring coarse grouping and minimum group size in Milestone 2+.
AGGREGATION_ONLY_VIEWS: frozenset[str] = frozenset(
    {
        "v_operational_tasks",
        "v_customer_complaints",
        "v_service_tickets",
    }
)


class AnalyticsService:
    """Executes curated analytics.* queries over the pooled analytics_readonly engine."""

    def __init__(self, *, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()

    def resolve_authorized_scope(
        self,
        ctx: AuthenticatedContext,
        *,
        requested_store_id: uuid.UUID | None,
        org_wide: bool = False,
    ) -> tuple[str, uuid.UUID | None]:
        """Derive authoritative analytics scope solely from AuthenticatedContext."""
        if ctx.role == "Manager":
            if org_wide or (
                requested_store_id is not None and requested_store_id != ctx.store_id
            ):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail={
                        "code": "AUTHZ_STORE_FORBIDDEN",
                        "message": "Managers are restricted to their assigned store.",
                    },
                )
            if ctx.store_id is None:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail={
                        "code": "AUTHZ_STORE_REQUIRED",
                        "message": "Store scope is required.",
                    },
                )
            return "store", ctx.store_id

        if ctx.role != "Administrator":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"code": "AUTHZ_FORBIDDEN", "message": "Analytics role forbidden."},
            )

        if org_wide:
            if requested_store_id is not None:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail={
                        "code": "ANALYTICS_SCOPE_CONFLICT",
                        "message": "Cannot specify store_id when org_wide is true.",
                    },
                )
            return "org_wide", None

        if requested_store_id is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={
                    "code": "ANALYTICS_STORE_REQUIRED",
                    "message": "store_id is required unless org_wide is explicitly enabled.",
                },
            )
        return "store", requested_store_id

    def _run_ticketed_query(
        self,
        app_db: Session,
        *,
        ctx: AuthenticatedContext,
        target_label: str,
        sql_text: str,
        params: dict[str, Any],
        requested_store_id: uuid.UUID | None,
        org_wide: bool,
        analytics_session_factory: sessionmaker[Session] | None = None,
        audit_extra: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        """Issue a 30s single-use ticket on app_db and execute read-only SQL as analytics."""
        start = time.perf_counter()
        scope_mode, target_store_id = self.resolve_authorized_scope(
            ctx, requested_store_id=requested_store_id, org_wide=org_wide
        )
        raw_ticket = security_context.issue_analytics_ticket(
            app_db,
            organization_id=ctx.organization_id,
            store_id=target_store_id,
            actor_role=ctx.role,
            scope_mode=scope_mode,
            actor_user_id=ctx.user_id,
        )
        audit_details: dict[str, Any] = {"scope_mode": scope_mode}
        if audit_extra:
            audit_details.update(audit_extra)
        with contextlib.suppress(Exception), app_db.begin_nested():
            audit_service.record_event(
                app_db,
                event_type="copilot.analytics_query",
                outcome="issued",
                visibility_scope="store_policy_permitted",
                organization_id=ctx.organization_id,
                store_id=target_store_id,
                actor_user_id=ctx.user_id,
                actor_role=ctx.role,
                target_type="analytics_dataset",
                target_id=target_label,
                details=audit_details,
            )
        app_db.commit()
        # Re-establish the caller's transaction-scoped RLS context after committing the ticket
        # so subsequent queries on app_db (e.g., comparison queries, conversation persistence)
        # remain authorized under app_runtime + FORCE ROW LEVEL SECURITY.
        security_context.set_security_context(
            app_db,
            organization_id=ctx.organization_id,
            store_id=None if ctx.role == "Administrator" else ctx.store_id,
            actor_role=ctx.role,
            scope_mode="org_wide" if ctx.role == "Administrator" else "store",
            actor_user_id=ctx.user_id,
        )

        factory = analytics_session_factory or get_analytics_session_factory(
            settings=self._settings
        )
        timeout_ms = int(self._settings.analytics_statement_timeout_ms)
        analytics_db = factory()
        outcome = "success"
        row_count = 0
        error_type: str | None = None
        try:
            analytics_db.execute(text(f"SET LOCAL statement_timeout = '{timeout_ms}ms'"))
            analytics_db.execute(text("SET LOCAL idle_in_transaction_session_timeout = '5000ms'"))
            security_context.claim_analytics_ticket(analytics_db, raw_ticket=raw_ticket)
            analytics_db.execute(text("SET LOCAL transaction_read_only = on"))
            try:
                with analytics_db.begin_nested():
                    rows = analytics_db.execute(text(sql_text), params).mappings()
                    result = [dict(r) for r in rows]
                    row_count = len(result)
            except Exception as exc:
                outcome = "error"
                error_type = type(exc).__name__
                # Commit the outer transaction so the single-use ticket deletion is preserved
                # even when the analytics query fails (prevents ticket replay on query failure).
                analytics_db.commit()
                raise
            analytics_db.commit()
            return result
        except Exception as exc:
            outcome = "error"
            error_type = error_type or type(exc).__name__
            if analytics_db.in_transaction():
                analytics_db.rollback()
            raise
        finally:
            duration_ms = round((time.perf_counter() - start) * 1000.0, 2)
            analytics_db.close()
            logger.info(
                "analytics.query.completed",
                extra={
                    "event": "analytics.query.completed",
                    "target": target_label,
                    "scope_mode": scope_mode,
                    "outcome": outcome,
                    "row_count": row_count,
                    "duration_ms": duration_ms,
                    "error_type": error_type,
                },
            )

    def execute_compiled_query(
        self,
        app_db: Session,
        *,
        ctx: AuthenticatedContext,
        compiled: CompiledAnalyticsQuery,
        requested_store_id: uuid.UUID | None = None,
        org_wide: bool = False,
        analytics_session_factory: sessionmaker[Session] | None = None,
    ) -> tuple[list[dict[str, Any]], bool]:
        """Execute ONLY a CompiledAnalyticsQuery over the ticketed analytics_readonly pool."""
        if not isinstance(compiled, CompiledAnalyticsQuery):
            raise TypeError(
                "execute_compiled_query accepts only CompiledAnalyticsQuery objects "
                "(raw SQL is forbidden)."
            )
        rows = self._run_ticketed_query(
            app_db,
            ctx=ctx,
            target_label=compiled.target_label,
            sql_text=compiled.sql_text,
            params=compiled.params,
            requested_store_id=requested_store_id,
            org_wide=org_wide,
            analytics_session_factory=analytics_session_factory,
            audit_extra=compiled.safe_audit_metadata,
        )
        truncated = len(rows) > compiled.limit
        return rows[: compiled.limit], truncated

    def query_curated_view(
        self,
        app_db: Session,
        *,
        ctx: AuthenticatedContext,
        view_name: str,
        requested_store_id: uuid.UUID | None = None,
        org_wide: bool = False,
        limit: int = 100,
        analytics_session_factory: sessionmaker[Session] | None = None,
    ) -> list[dict[str, Any]]:
        """Query an allowlisted analytics.* view over the pooled analytics_readonly engine."""
        if view_name not in ALLOWED_ANALYTICS_VIEWS:
            raise ValueError(f"View '{view_name}' is not in the curated analytics allowlist.")
        bounded_limit = max(1, min(int(limit), 200))
        return self._run_ticketed_query(
            app_db,
            ctx=ctx,
            target_label=f"analytics.{view_name}",
            sql_text=f"SELECT * FROM analytics.{view_name} LIMIT :lim",
            params={"lim": bounded_limit},
            requested_store_id=requested_store_id,
            org_wide=org_wide,
            analytics_session_factory=analytics_session_factory,
        )

    def query_sales_inventory_window(
        self,
        app_db: Session,
        *,
        ctx: AuthenticatedContext,
        days: int = 30,
        start_date: date | None = None,
        end_date: date | None = None,
        requested_store_id: uuid.UUID | None = None,
        org_wide: bool = False,
        limit: int = 100,
        analytics_session_factory: sessionmaker[Session] | None = None,
    ) -> list[dict[str, Any]]:
        """Query analytics.fn_sales_inventory_window using simulated store clock dates."""
        scope_mode, target_store_id = self.resolve_authorized_scope(
            ctx, requested_store_id=requested_store_id, org_wide=org_wide
        )
        bounded_limit = max(1, min(int(limit), 200))
        bounded_days = max(1, min(int(days), 366))

        if start_date is None or end_date is None:
            if target_store_id is None:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail={
                        "code": "ANALYTICS_DATE_RANGE_REQUIRED",
                        "message": (
                            "Explicit start_date and end_date are required for "
                            "org-wide sales/inventory queries."
                        ),
                    },
                )
            sim_now = simulated_clock_service.get_current_time(app_db, target_store_id)
            resolved_end = sim_now.date()
            resolved_start = resolved_end - timedelta(days=bounded_days - 1)
        else:
            resolved_start = start_date
            resolved_end = end_date

        if resolved_end < resolved_start:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={
                    "code": "ANALYTICS_INVALID_DATE_RANGE",
                    "message": "end_date must be on or after start_date.",
                },
            )
        if (resolved_end - resolved_start).days > 366:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={
                    "code": "ANALYTICS_DATE_RANGE_TOO_LARGE",
                    "message": "Date window cannot exceed 366 days.",
                },
            )

        return self._run_ticketed_query(
            app_db,
            ctx=ctx,
            target_label="analytics.fn_sales_inventory_window",
            sql_text=(
                "SELECT * FROM analytics.fn_sales_inventory_window(:start_date, :end_date) "
                "LIMIT :lim"
            ),
            params={
                "start_date": resolved_start,
                "end_date": resolved_end,
                "lim": bounded_limit,
            },
            requested_store_id=target_store_id if scope_mode == "store" else None,
            org_wide=org_wide,
            analytics_session_factory=analytics_session_factory,
        )

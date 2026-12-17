"""Isolated read-only analytics service using dedicated analytics_readonly pool and tickets."""

import uuid
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.core.deps import AuthenticatedContext
from app.db import security_context
from app.db.session import create_analytics_session_factory

ALLOWED_ANALYTICS_VIEWS: frozenset[str] = frozenset(
    {
        "v_daily_sales",
        "v_pos_transactions",
        "v_inventory_health",
        "v_sku_catalog",
        "v_purchase_orders",
        "v_shift_coverage",
        "v_monitoring_findings",
    }
)


class AnalyticsService:
    """Executes curated analytics.* view queries over an isolated analytics_readonly pool."""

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
        """Issue a 30s single-use ticket on app_db and query an allowlisted view as analytics."""
        if view_name not in ALLOWED_ANALYTICS_VIEWS:
            raise ValueError(f"View '{view_name}' is not in the curated analytics allowlist.")
        bounded_limit = max(1, min(int(limit), 200))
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
        app_db.commit()

        owned_engine = None
        if analytics_session_factory is None:
            owned_engine, analytics_session_factory = create_analytics_session_factory(
                settings=self._settings
            )

        analytics_db = analytics_session_factory()
        try:
            analytics_db.execute(text("SET LOCAL statement_timeout = '5000ms'"))
            security_context.claim_analytics_ticket(analytics_db, raw_ticket=raw_ticket)
            try:
                with analytics_db.begin_nested():
                    rows = analytics_db.execute(
                        text(f"SELECT * FROM analytics.{view_name} LIMIT :lim"),
                        {"lim": bounded_limit},
                    ).mappings()
                    result = [dict(r) for r in rows]
            except Exception:
                # Commit the outer transaction so the single-use ticket deletion is preserved
                # even when the analytics query fails (prevents ticket replay on query failure).
                analytics_db.commit()
                raise
            analytics_db.commit()
            return result
        except Exception:
            if analytics_db.in_transaction():
                analytics_db.rollback()
            raise
        finally:
            analytics_db.close()
            if owned_engine is not None:
                owned_engine.dispose()

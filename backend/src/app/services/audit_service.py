"""Append-only audit logging service with secret redaction and visibility filtering."""

import uuid
from typing import Any

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from app.models.audit_log import AuditLog
from app.observability.logging import get_current_trace_fields

_SENSITIVE_KEY_FRAGMENTS = (
    "password",
    "secret",
    "token",
    "authorization",
    "cookie",
    "dsn",
    "database_url",
    "api_key",
    "bearer",
    "credential",
    "ciphertext",
    "encryption_key",
    "header",
)


def sanitize_details(details: dict[str, Any] | None) -> dict[str, Any]:
    """Recursively redact sensitive keys before persisting audit metadata."""
    if not details:
        return {}
    sanitized: dict[str, Any] = {}
    for key, value in details.items():
        lowered = key.lower()
        if any(fragment in lowered for fragment in _SENSITIVE_KEY_FRAGMENTS):
            sanitized[key] = "[REDACTED]"
        elif isinstance(value, dict):
            sanitized[key] = sanitize_details(value)
        elif isinstance(value, list):
            sanitized[key] = [
                sanitize_details(item) if isinstance(item, dict) else item for item in value
            ]
        else:
            sanitized[key] = value
    return sanitized


def record_event(
    db: Session,
    *,
    event_type: str,
    outcome: str,
    visibility_scope: str = "admin_only",
    organization_id: uuid.UUID | None = None,
    store_id: uuid.UUID | None = None,
    actor_user_id: uuid.UUID | None = None,
    actor_role: str | None = None,
    target_type: str | None = None,
    target_id: str | None = None,
    details: dict[str, Any] | None = None,
) -> AuditLog:
    """Insert an append-only audit log record (no update/delete methods exposed)."""
    sanitized_details = sanitize_details(details)
    if "trace_id" not in sanitized_details:
        trace_id, _ = get_current_trace_fields()
        if trace_id is not None:
            sanitized_details["trace_id"] = trace_id
    entry = AuditLog(
        organization_id=organization_id,
        store_id=store_id,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        event_type=event_type,
        target_type=target_type,
        target_id=target_id,
        outcome=outcome,
        visibility_scope=visibility_scope,
        details_json=sanitized_details,
    )
    db.add(entry)
    db.flush()
    return entry


def list_events(
    db: Session,
    *,
    viewer_role: str,
    viewer_store_id: uuid.UUID | None,
    filter_store_id: uuid.UUID | None = None,
    event_type: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[AuditLog]:
    """Query audit logs enforcing Administrator vs. Manager visibility rules."""
    stmt: Select[tuple[AuditLog]] = select(AuditLog).order_by(AuditLog.occurred_at.desc())

    if viewer_role != "Administrator":
        stmt = stmt.where(
            AuditLog.store_id == viewer_store_id,
            AuditLog.visibility_scope == "store_policy_permitted",
        )
    elif filter_store_id is not None:
        stmt = stmt.where(AuditLog.store_id == filter_store_id)

    if event_type is not None and event_type.strip():
        escaped = (
            event_type.strip()
            .replace("\\", "\\\\")
            .replace("%", "\\%")
            .replace("_", "\\_")
        )
        stmt = stmt.where(AuditLog.event_type.ilike(f"%{escaped}%", escape="\\"))

    stmt = stmt.limit(limit).offset(offset)
    return list(db.scalars(stmt).all())


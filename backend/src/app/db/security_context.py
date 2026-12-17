"""Database-backed authentication bootstrap and transaction-scoped security context helpers."""

import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import text
from sqlalchemy.orm import Session


@dataclass(frozen=True)
class LoginBootstrapIdentity:
    """Minimum user identity fields returned by security_ctx.authenticate_login."""

    user_id: uuid.UUID
    organization_id: uuid.UUID
    store_id: uuid.UUID | None
    role: str
    is_active: bool


@dataclass(frozen=True)
class SessionBootstrapIdentity:
    """Minimum session identity fields returned by security_ctx.authenticate_session."""

    user_id: uuid.UUID
    organization_id: uuid.UUID
    store_id: uuid.UUID | None
    role: str
    session_expires_at: datetime


@dataclass(frozen=True)
class RefreshBootstrapIdentity:
    """Minimum refresh-token identity fields returned by security_ctx.authenticate_refresh_token."""

    token_id: uuid.UUID
    session_id: uuid.UUID
    user_id: uuid.UUID
    organization_id: uuid.UUID
    store_id: uuid.UUID | None
    role: str
    is_active: bool
    token_expires_at: datetime
    token_used_at: datetime | None
    token_revoked_at: datetime | None
    session_expires_at: datetime
    session_revoked_at: datetime | None


def authenticate_login(db: Session, *, email: str) -> LoginBootstrapIdentity | None:
    """Call security_ctx.authenticate_login without exposing password hashes."""
    row = db.execute(
        text(
            "SELECT user_id, organization_id, store_id, role, is_active "
            "FROM security_ctx.authenticate_login(:email)"
        ),
        {"email": email},
    ).first()
    if row is None:
        return None
    return LoginBootstrapIdentity(
        user_id=row[0],
        organization_id=row[1],
        store_id=row[2],
        role=str(row[3]),
        is_active=bool(row[4]),
    )


def authenticate_session(
    db: Session, *, session_id: uuid.UUID, user_id: uuid.UUID
) -> SessionBootstrapIdentity | None:
    """Call security_ctx.authenticate_session for live JWT session verification."""
    row = db.execute(
        text(
            "SELECT user_id, organization_id, store_id, role, session_expires_at "
            "FROM security_ctx.authenticate_session(:session_id, :user_id)"
        ),
        {"session_id": session_id, "user_id": user_id},
    ).first()
    if row is None:
        return None
    return SessionBootstrapIdentity(
        user_id=row[0],
        organization_id=row[1],
        store_id=row[2],
        role=str(row[3]),
        session_expires_at=row[4],
    )


def authenticate_refresh_token(
    db: Session, *, token_hash: str
) -> RefreshBootstrapIdentity | None:
    """Call security_ctx.authenticate_refresh_token without exposing secrets."""
    row = db.execute(
        text(
            "SELECT token_id, session_id, user_id, organization_id, store_id, role, "
            "is_active, token_expires_at, token_used_at, token_revoked_at, "
            "session_expires_at, session_revoked_at "
            "FROM security_ctx.authenticate_refresh_token(:token_hash)"
        ),
        {"token_hash": token_hash},
    ).first()
    if row is None:
        return None
    return RefreshBootstrapIdentity(
        token_id=row[0],
        session_id=row[1],
        user_id=row[2],
        organization_id=row[3],
        store_id=row[4],
        role=str(row[5]),
        is_active=bool(row[6]),
        token_expires_at=row[7],
        token_used_at=row[8],
        token_revoked_at=row[9],
        session_expires_at=row[10],
        session_revoked_at=row[11],
    )


def set_security_context(
    db: Session,
    *,
    organization_id: uuid.UUID,
    store_id: uuid.UUID | None,
    actor_role: str,
    scope_mode: str,
    actor_user_id: uuid.UUID | None = None,
    job_id: uuid.UUID | None = None,
) -> None:
    """Establish validated, transaction-immutable context via security_ctx.set_context."""
    db.execute(
        text(
            "SELECT security_ctx.set_context("
            ":organization_id, :store_id, :actor_role, :scope_mode, :actor_user_id, :job_id)"
        ),
        {
            "organization_id": organization_id,
            "store_id": store_id,
            "actor_role": actor_role,
            "scope_mode": scope_mode,
            "actor_user_id": actor_user_id,
            "job_id": job_id,
        },
    )


def cleanup_stale_contexts(db: Session, *, batch_limit: int = 1000) -> int:
    """Delete only committed/aborted context rows older than pg_snapshot_xmin."""
    deleted = db.execute(
        text("SELECT security_ctx.cleanup_stale_contexts(:batch_limit)"),
        {"batch_limit": batch_limit},
    ).scalar()
    return int(deleted or 0)


def worker_claim_next_job(
    db: Session,
    *,
    worker_id: str,
    lease_seconds: int,
    now: datetime,
) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID] | None:
    """Atomically claim next queued job via constrained SECURITY DEFINER function."""
    row = db.execute(
        text(
            "SELECT job_id, organization_id, store_id "
            "FROM security_ctx.worker_claim_next_job(:worker_id, :lease_seconds, :now)"
        ),
        {"worker_id": worker_id, "lease_seconds": lease_seconds, "now": now},
    ).first()
    if row is None:
        return None
    return row[0], row[1], row[2]


def worker_recover_expired_leases(
    db: Session,
    *,
    now: datetime,
    backoff_base_seconds: int = 15,
    limit: int = 50,
) -> tuple[int, int, int, int]:
    """Recover expired worker leases via constrained SECURITY DEFINER function."""
    row = db.execute(
        text(
            "SELECT evaluating_requeued, evaluating_failed, "
            "executing_reconciliation, verifying_requeued "
            "FROM security_ctx.worker_recover_expired_leases(:now, :backoff, :limit)"
        ),
        {"now": now, "backoff": backoff_base_seconds, "limit": limit},
    ).one()
    return int(row[0]), int(row[1]), int(row[2]), int(row[3])


def record_preauth_security_event(
    db: Session,
    *,
    event_type: str,
    outcome: str,
    target_id: str | None,
    reason: str,
) -> None:
    """Record unscoped pre-auth failure telemetry without broad audit_logs bypass."""
    db.execute(
        text(
            "SELECT security_ctx.record_preauth_security_event("
            ":event_type, :outcome, :target_id, :reason)"
        ),
        {
            "event_type": event_type,
            "outcome": outcome,
            "target_id": target_id,
            "reason": reason,
        },
    )


def resolve_org_store_by_code(
    db: Session,
    *,
    org_code: str,
    store_code: str | None = None,
) -> tuple[uuid.UUID, uuid.UUID | None] | None:
    """Resolve organization/store UUIDs by code for declarative MCP config sync."""
    row = db.execute(
        text(
            "SELECT organization_id, store_id "
            "FROM security_ctx.resolve_org_store_by_code(:org_code, :store_code)"
        ),
        {"org_code": org_code, "store_code": store_code},
    ).first()
    if row is None:
        return None
    return row[0], row[1]


def hash_analytics_ticket(raw_ticket: str) -> str:
    """Return SHA-256 hex digest of an opaque analytics ticket."""
    return hashlib.sha256(raw_ticket.encode("utf-8")).hexdigest()


def issue_analytics_ticket(
    db: Session,
    *,
    organization_id: uuid.UUID,
    store_id: uuid.UUID | None,
    actor_role: str,
    scope_mode: str,
    actor_user_id: uuid.UUID,
) -> str:
    """Issue a CSPRNG single-use 30s analytics ticket, persisting only its SHA-256 hash."""
    raw_ticket = secrets.token_urlsafe(32)
    ticket_hash = hash_analytics_ticket(raw_ticket)
    db.execute(
        text(
            "SELECT security_ctx.issue_analytics_ticket("
            ":ticket_hash, :organization_id, :store_id, :actor_role, :scope_mode, :actor_user_id)"
        ),
        {
            "ticket_hash": ticket_hash,
            "organization_id": organization_id,
            "store_id": store_id,
            "actor_role": actor_role,
            "scope_mode": scope_mode,
            "actor_user_id": actor_user_id,
        },
    )
    return raw_ticket


def claim_analytics_ticket(analytics_db: Session, *, raw_ticket: str) -> None:
    """Atomically consume a single-use analytics ticket on the analytics_readonly connection."""
    ticket_hash = hash_analytics_ticket(raw_ticket)
    analytics_db.execute(
        text("SELECT security_ctx.claim_analytics_ticket(:ticket_hash)"),
        {"ticket_hash": ticket_hash},
    )


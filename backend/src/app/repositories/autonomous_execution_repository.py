"""PostgreSQL repository for Autonomous Execution (flush-only; caller owns transaction)."""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import Select, exists, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.models.autonomous_execution import AutonomousExecutionJob, AutonomousExecutionState
from app.models.task_desk import SimulatedNotification


@dataclass(frozen=True)
class LeaseRecoveryResult:
    """Counts of expired-lease jobs recovered per stage."""

    evaluating_requeued: int = 0
    evaluating_failed: int = 0
    executing_reconciliation: int = 0
    verifying_requeued: int = 0


class AutonomousExecutionRepository:
    """Data-access layer for autonomous_execution_states, jobs, and notifications.

    All methods flush without committing so callers retain transaction and lock ownership.
    """

    def ensure_and_lock_state(
        self,
        db: Session,
        *,
        organization_id: uuid.UUID,
        store_id: uuid.UUID,
    ) -> AutonomousExecutionState:
        """Ensure 1:1 AutonomousExecutionState row exists and acquire FOR UPDATE lock."""
        stmt = (
            pg_insert(AutonomousExecutionState)
            .values(
                id=uuid.uuid4(),
                organization_id=organization_id,
                store_id=store_id,
                status="active",
            )
            .on_conflict_do_nothing(constraint="uq_auto_exec_states_store_id")
        )
        db.execute(stmt)
        db.flush()
        state = db.scalar(
            select(AutonomousExecutionState)
            .where(AutonomousExecutionState.store_id == store_id)
            .with_for_update()
        )
        assert state is not None
        return state

    def get_state(
        self,
        db: Session,
        *,
        organization_id: uuid.UUID,
        store_id: uuid.UUID,
    ) -> AutonomousExecutionState | None:
        return db.scalar(
            select(AutonomousExecutionState).where(
                AutonomousExecutionState.organization_id == organization_id,
                AutonomousExecutionState.store_id == store_id,
            )
        )

    def enqueue_job_idempotent(
        self,
        db: Session,
        job: AutonomousExecutionJob,
    ) -> tuple[AutonomousExecutionJob, bool]:
        """Insert a new job idempotently by (organization_id, store_id, idempotency_key)."""
        existing = db.scalar(
            select(AutonomousExecutionJob).where(
                AutonomousExecutionJob.organization_id == job.organization_id,
                AutonomousExecutionJob.store_id == job.store_id,
                AutonomousExecutionJob.idempotency_key == job.idempotency_key,
            )
        )
        if existing is not None:
            return existing, False
        db.add(job)
        db.flush()
        return job, True

    def has_active_shortage_job(
        self,
        db: Session,
        *,
        organization_id: uuid.UUID,
        store_id: uuid.UUID,
        shortage_scope_key: str,
        activity_codes: tuple[str, ...] = ("AUT-12", "AUT-13"),
    ) -> AutonomousExecutionJob | None:
        """Return active shortage-resolution job (including reconciliation_required) for SKU."""
        return db.scalar(
            select(AutonomousExecutionJob).where(
                AutonomousExecutionJob.organization_id == organization_id,
                AutonomousExecutionJob.store_id == store_id,
                AutonomousExecutionJob.shortage_scope_key == shortage_scope_key,
                AutonomousExecutionJob.activity_code.in_(activity_codes),
                AutonomousExecutionJob.status.in_(
                    (
                        "queued",
                        "evaluating",
                        "awaiting_h_approval",
                        "executing",
                        "verifying",
                        "reconciliation_required",
                    )
                ),
            )
        )

    def claim_next_job(
        self,
        db: Session,
        *,
        worker_id: str,
        lease_seconds: int,
        now: datetime | None = None,
    ) -> AutonomousExecutionJob | None:
        """Atomically claim the next eligible queued job for an active (non-paused) store.

        Uses SELECT ... FOR UPDATE SKIP LOCKED and coordinates with a FOR UPDATE lock
        on AutonomousExecutionState as a race-safe pause fence.
        """
        ts = now or datetime.now(UTC)
        paused_exists = exists().where(
            AutonomousExecutionState.store_id == AutonomousExecutionJob.store_id,
            AutonomousExecutionState.status == "paused",
        )
        stmt = (
            select(AutonomousExecutionJob)
            .where(
                AutonomousExecutionJob.status == "queued",
                or_(
                    AutonomousExecutionJob.next_retry_at.is_(None),
                    AutonomousExecutionJob.next_retry_at <= ts,
                ),
                ~paused_exists,
            )
            .order_by(AutonomousExecutionJob.created_at.asc(), AutonomousExecutionJob.id.asc())
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        job = db.scalar(stmt)
        if job is None:
            return None

        # Race-safe pause fence: lock store execution state before committing claim
        state = self.ensure_and_lock_state(
            db,
            organization_id=job.organization_id,
            store_id=job.store_id,
        )
        if state.status == "paused":
            return None

        # Determine target active status while preserving lifecycle_stage & idempotency_key
        if job.lifecycle_stage == "verification":
            job.status = "verifying"
        elif job.lifecycle_stage == "execution":
            job.status = "executing"
        else:
            job.status = "evaluating"
            job.lifecycle_stage = "eligibility"

        job.lease_owner = worker_id
        job.lease_expires_at = ts + timedelta(seconds=lease_seconds)
        if job.started_at is None:
            job.started_at = ts
        job.updated_at = ts
        db.flush()
        return job

    def renew_lease(
        self,
        db: Session,
        *,
        job_id: uuid.UUID,
        worker_id: str,
        lease_seconds: int,
        now: datetime | None = None,
    ) -> bool:
        """Extend lease_expires_at only if owned by worker_id in an active stage."""
        ts = now or datetime.now(UTC)
        job = db.scalar(
            select(AutonomousExecutionJob)
            .where(
                AutonomousExecutionJob.id == job_id,
                AutonomousExecutionJob.lease_owner == worker_id,
                AutonomousExecutionJob.status.in_(("evaluating", "executing", "verifying")),
            )
            .with_for_update()
        )
        if job is None:
            return False
        job.lease_expires_at = ts + timedelta(seconds=lease_seconds)
        job.updated_at = ts
        db.flush()
        return True

    def find_and_recover_expired_leases(
        self,
        db: Session,
        *,
        now: datetime | None = None,
        backoff_base_seconds: int = 15,
        limit: int = 50,
    ) -> LeaseRecoveryResult:
        """Recover expired-lease jobs safely by stage without blindly retrying mutations."""
        ts = now or datetime.now(UTC)
        expired = list(
            db.scalars(
                select(AutonomousExecutionJob)
                .where(
                    AutonomousExecutionJob.status.in_(("evaluating", "executing", "verifying")),
                    AutonomousExecutionJob.lease_expires_at.is_not(None),
                    AutonomousExecutionJob.lease_expires_at <= ts,
                )
                .order_by(AutonomousExecutionJob.lease_expires_at.asc())
                .limit(limit)
                .with_for_update(skip_locked=True)
            ).all()
        )

        eval_requeued = 0
        eval_failed = 0
        exec_reconcile = 0
        verify_requeued = 0

        for job in expired:
            job.lease_owner = None
            job.lease_expires_at = None
            job.updated_at = ts

            if job.status == "evaluating":
                if job.attempt_count < job.max_retries:
                    backoff = backoff_base_seconds * (2**job.attempt_count)
                    job.attempt_count += 1
                    job.status = "queued"
                    job.next_retry_at = ts + timedelta(seconds=backoff)
                    job.error_code = "LEASE_EXPIRED_RETRY"
                    job.error_summary = "Worker lease expired during evaluation; requeued."
                    eval_requeued += 1
                else:
                    job.status = "failed"
                    job.error_code = "MAX_RETRIES_EXCEEDED"
                    job.error_summary = "Worker lease expired and max retries exhausted."
                    eval_failed += 1
            elif job.status == "executing":
                # Never blindly retry an ambiguous operational mutation
                job.status = "reconciliation_required"
                job.error_code = "LEASE_EXPIRED_EXECUTING"
                job.error_summary = (
                    "Worker lease expired during execution; reconciliation required."
                )
                exec_reconcile += 1
            elif job.status == "verifying":
                # Mutation already attempted; safe to requeue for idempotent read-back verification
                job.status = "queued"
                job.lifecycle_stage = "verification"
                job.next_retry_at = ts
                job.error_code = "LEASE_EXPIRED_VERIFYING"
                job.error_summary = (
                    "Worker lease expired during verification; requeued for read-back."
                )
                verify_requeued += 1

        db.flush()
        return LeaseRecoveryResult(
            evaluating_requeued=eval_requeued,
            evaluating_failed=eval_failed,
            executing_reconciliation=exec_reconcile,
            verifying_requeued=verify_requeued,
        )

    def get_job_by_id(
        self,
        db: Session,
        *,
        organization_id: uuid.UUID,
        store_id: uuid.UUID,
        job_id: uuid.UUID,
    ) -> AutonomousExecutionJob | None:
        return db.scalar(
            select(AutonomousExecutionJob).where(
                AutonomousExecutionJob.id == job_id,
                AutonomousExecutionJob.organization_id == organization_id,
                AutonomousExecutionJob.store_id == store_id,
            )
        )

    def get_job_by_h_approval_id(
        self,
        db: Session,
        *,
        h_approval_request_id: uuid.UUID,
    ) -> AutonomousExecutionJob | None:
        return db.scalar(
            select(AutonomousExecutionJob).where(
                AutonomousExecutionJob.h_approval_request_id == h_approval_request_id
            )
        )

    def get_awaiting_job_by_task_id(
        self,
        db: Session,
        *,
        store_id: uuid.UUID,
        linked_task_id: uuid.UUID,
    ) -> AutonomousExecutionJob | None:
        return db.scalar(
            select(AutonomousExecutionJob).where(
                AutonomousExecutionJob.store_id == store_id,
                AutonomousExecutionJob.linked_task_id == linked_task_id,
                AutonomousExecutionJob.status == "awaiting_task_completion",
            )
        )

    def list_jobs(
        self,
        db: Session,
        *,
        organization_id: uuid.UUID,
        store_id: uuid.UUID,
        status: str | None = None,
        activity_code: str | None = None,
        classification: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[AutonomousExecutionJob]:
        stmt: Select[tuple[AutonomousExecutionJob]] = (
            select(AutonomousExecutionJob)
            .where(
                AutonomousExecutionJob.organization_id == organization_id,
                AutonomousExecutionJob.store_id == store_id,
            )
            .order_by(AutonomousExecutionJob.created_at.desc())
        )
        if status is not None:
            stmt = stmt.where(AutonomousExecutionJob.status == status)
        if activity_code is not None:
            stmt = stmt.where(AutonomousExecutionJob.activity_code == activity_code)
        if classification is not None:
            stmt = stmt.where(AutonomousExecutionJob.classification == classification)
        stmt = stmt.limit(limit).offset(offset)
        return list(db.scalars(stmt).all())

    def list_notifications(
        self,
        db: Session,
        *,
        organization_id: uuid.UUID,
        store_id: uuid.UUID,
        task_id: uuid.UUID | None = None,
        notification_type: str | None = None,
        recipient_type: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[SimulatedNotification]:
        stmt: Select[tuple[SimulatedNotification]] = (
            select(SimulatedNotification)
            .where(
                SimulatedNotification.organization_id == organization_id,
                SimulatedNotification.store_id == store_id,
            )
            .order_by(SimulatedNotification.sent_at_sim_time.desc())
        )
        if task_id is not None:
            stmt = stmt.where(SimulatedNotification.task_id == task_id)
        if notification_type is not None:
            stmt = stmt.where(SimulatedNotification.notification_type == notification_type)
        if recipient_type is not None:
            stmt = stmt.where(SimulatedNotification.recipient_type == recipient_type)
        stmt = stmt.limit(limit).offset(offset)
        return list(db.scalars(stmt).all())


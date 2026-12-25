"""Dedicated PostgreSQL-backed background worker for Feature 006 (ADR-031)."""

import logging
import os
import signal
import socket
import time
import uuid
from datetime import UTC, datetime
from typing import Any

from opentelemetry import trace
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db import security_context
from app.db.session import SessionLocal
from app.models.autonomous_execution import AutonomousExecutionJob
from app.models.workflow import WorkflowExecution, WorkflowExecutionStep
from app.observability.langfuse_client import shutdown_langfuse
from app.observability.propagation import extract_trace_context
from app.observability.telemetry import (
    get_metrics,
    get_tracer,
    record_worker_queue_snapshot,
    shutdown_telemetry,
)
from app.repositories.autonomous_execution_repository import (
    AutonomousExecutionRepository,
    LeaseRecoveryResult,
)
from app.services.autonomous_execution_service import AutonomousExecutionService
from app.services.workflow_scheduler_service import WorkflowSchedulerService
from app.services.workflow_step_runner import WorkflowStepRunner

logger = logging.getLogger(__name__)


class AutonomousWorkerService:
    """Claims queued jobs atomically with SKIP LOCKED, enforces pause fence, and recovers leases."""

    def __init__(
        self,
        *,
        worker_id: str | None = None,
        repository: AutonomousExecutionRepository | None = None,
        execution_service: AutonomousExecutionService | None = None,
        settings: Settings | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self.worker_id = worker_id or f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:8]}"
        self._repo = repository or AutonomousExecutionRepository()
        self._exec_service = execution_service or AutonomousExecutionService(
            repository=self._repo, settings=self._settings
        )

    def recover_expired_leases(
        self, db: Session, *, now: datetime | None = None
    ) -> LeaseRecoveryResult:
        """Recover expired evaluating/executing/verifying leases safely and commit."""
        ts = now or datetime.now(UTC)
        eval_req, eval_fail, exec_rec, ver_req = security_context.worker_recover_expired_leases(
            db,
            now=ts,
            backoff_base_seconds=self._settings.execution_worker_backoff_base_seconds,
        )
        db.commit()
        return LeaseRecoveryResult(
            evaluating_requeued=eval_req,
            evaluating_failed=eval_fail,
            executing_reconciliation=exec_rec,
            verifying_requeued=ver_req,
        )

    def run_once(
        self,
        db: Session,
        *,
        now: datetime | None = None,
        recover_leases: bool = True,
    ) -> AutonomousExecutionJob | None:
        """Optionally recover expired leases, claim one eligible queued job, and execute it."""
        ts = now or datetime.now(UTC)
        if recover_leases:
            self.recover_expired_leases(db, now=ts)

        claimed_ref = security_context.worker_claim_next_job(
            db,
            worker_id=self.worker_id,
            lease_seconds=self._settings.execution_worker_lease_seconds,
            now=ts,
        )
        if claimed_ref is None:
            db.commit()
            return None
        db.commit()

        job_id, org_id, store_id = claimed_ref
        exec_start = time.perf_counter()
        try:
            security_context.set_security_context(
                db,
                organization_id=org_id,
                store_id=store_id,
                actor_role="system_worker",
                scope_mode="store",
                actor_user_id=None,
                job_id=job_id,
            )
            claimed = db.get(AutonomousExecutionJob, job_id)
            if claimed is None:
                raise RuntimeError(f"Claimed job {job_id} not visible in scoped transaction.")

            payload_json = getattr(claimed, "payload_json", None)
            parent_ctx = (
                extract_trace_context(payload_json) if isinstance(payload_json, dict) else None
            )
            activity_code = str(getattr(claimed, "activity_code", None) or "unknown")
            raw_attempt = getattr(claimed, "attempt_count", None)
            attempt_count = int(raw_attempt) if isinstance(raw_attempt, int) else 0
            queue_wait_ms: float | None = None
            raw_created_at = getattr(claimed, "created_at", None)
            if isinstance(raw_created_at, datetime):
                created_at = (
                    raw_created_at
                    if raw_created_at.tzinfo is not None
                    else raw_created_at.replace(tzinfo=UTC)
                )
                queue_wait_ms = max(0.0, (ts - created_at).total_seconds() * 1000.0)

            tracer = get_tracer("app.worker")
            with tracer.start_as_current_span(
                "worker.job.execute",
                context=parent_ctx,
                attributes={
                    "asm.job.id": str(claimed.id),
                    "asm.job.activity_code": activity_code,
                    "asm.job.attempt_count": attempt_count,
                    "asm.worker.id": self.worker_id,
                },
            ) as span:
                if queue_wait_ms is not None:
                    span.set_attribute("asm.job.queue_wait_ms", round(queue_wait_ms, 2))
                try:
                    self._exec_service.process_claimed_job(
                        db,
                        job=claimed,
                        worker_id=self.worker_id,
                        actor_role="system_worker",
                    )
                    db.commit()
                    outcome = str(getattr(claimed, "status", None) or "unknown")
                    span.set_attribute("asm.job.outcome", outcome)
                    error_code = getattr(claimed, "error_code", None)
                    if error_code:
                        span.set_attribute("asm.job.error_code", str(error_code))
                    duration_ms = (time.perf_counter() - exec_start) * 1000.0
                    m = get_metrics()
                    if m is not None:
                        attrs = {
                            "activity.code": activity_code,
                            "outcome": outcome,
                        }
                        m.worker_jobs_total.add(1, attrs)
                        m.worker_job_duration_ms.record(duration_ms, attrs)
                        if attempt_count > 1:
                            m.worker_job_retries_total.add(1, {"activity.code": activity_code})
                    logger.info(
                        "Worker job processed.",
                        extra={
                            "event": "worker.job.completed",
                            "operation": f"worker.{activity_code}",
                            "job_id": str(claimed.id),
                            "activity_code": activity_code,
                            "attempt_count": attempt_count,
                            "outcome": outcome,
                            "queue_wait_ms": round(queue_wait_ms, 2)
                            if queue_wait_ms is not None
                            else None,
                            "duration_ms": round(duration_ms, 2),
                        },
                    )
                except Exception as exc:
                    span.record_exception(exc)
                    span.set_status(trace.Status(trace.StatusCode.ERROR, type(exc).__name__))
                    m = get_metrics()
                    if m is not None:
                        m.worker_jobs_total.add(
                            1,
                            {"activity.code": activity_code, "outcome": "error"},
                        )
                    logger.error(
                        "Worker job execution failed.",
                        exc_info=exc,
                        extra={
                            "event": "worker.job.failed",
                            "operation": f"worker.{activity_code}",
                            "job_id": str(claimed.id),
                            "activity_code": activity_code,
                            "attempt_count": attempt_count,
                        },
                    )
                    raise
        except Exception:
            db.rollback()
            raise
        db.refresh(claimed)
        return claimed

    def recover_expired_workflow_leases(
        self, db: Session, *, now: datetime | None = None
    ) -> tuple[int, int, int]:
        """Recover expired workflow step leases safely and commit."""
        ts = now or datetime.now(UTC)
        requeued, failed, reconciled = security_context.worker_recover_expired_workflow_leases(
            db,
            now=ts,
            backoff_base_seconds=self._settings.execution_worker_backoff_base_seconds,
        )
        db.commit()
        return requeued, failed, reconciled

    def run_workflow_step_once(
        self,
        db: Session,
        *,
        now: datetime | None = None,
        recover_leases: bool = True,
    ) -> WorkflowExecutionStep | None:
        """Optionally recover expired workflow leases, claim one queued step, and execute it."""
        ts = now or datetime.now(UTC)
        if recover_leases:
            self.recover_expired_workflow_leases(db, now=ts)

        claimed_ref = security_context.worker_claim_next_workflow_step(
            db,
            worker_id=self.worker_id,
            lease_seconds=self._settings.execution_worker_lease_seconds,
            now=ts,
        )
        if claimed_ref is None:
            db.commit()
            return None
        db.commit()

        step_id, _exec_id, org_id, store_id = claimed_ref
        step_start = time.perf_counter()
        try:
            security_context.set_security_context(
                db,
                organization_id=org_id,
                store_id=store_id,
                actor_role="system_worker",
                scope_mode="store",
                actor_user_id=None,
                job_id=step_id,
            )
            step_preview = db.get(WorkflowExecutionStep, step_id)
            parent_ctx = (
                extract_trace_context(step_preview.input_json)
                if step_preview is not None and isinstance(step_preview.input_json, dict)
                else None
            )
            if parent_ctx is None:
                exec_preview = db.get(WorkflowExecution, _exec_id)
                if exec_preview is not None and isinstance(
                    exec_preview.input_context_json, dict
                ):
                    parent_ctx = extract_trace_context(exec_preview.input_context_json)
            tracer = get_tracer("app.worker")
            with tracer.start_as_current_span(
                "worker.workflow_step.execute",
                context=parent_ctx,
                attributes={
                    "asm.workflow.step_id": str(step_id),
                    "asm.workflow.execution_id": str(_exec_id),
                    "asm.worker.id": self.worker_id,
                },
            ) as span:
                try:
                    step = WorkflowStepRunner(db, settings=self._settings).run_claimed_step(
                        step_id,
                        worker_id=self.worker_id,
                        actor_role="system_worker",
                    )
                    db.commit()
                    span.set_attribute("asm.workflow.step_status", step.status)
                    logger.info(
                        "Workflow step processed.",
                        extra={
                            "event": "worker.workflow_step.completed",
                            "operation": "worker.workflow_step",
                            "step_id": str(step.id),
                            "step_key": step.step_key,
                            "outcome": step.status,
                            "duration_ms": round((time.perf_counter() - step_start) * 1000.0, 2),
                        },
                    )
                except Exception as exc:
                    span.record_exception(exc)
                    span.set_status(trace.Status(trace.StatusCode.ERROR, type(exc).__name__))
                    raise
        except Exception:
            db.rollback()
            raise
        db.refresh(step)
        return step

    def run_loop(
        self, *, poll_interval_seconds: float = 2.0, max_iterations: int | None = None
    ) -> None:
        """Continuous worker loop suitable for container/Kubernetes execution."""
        stop_requested = False

        def _handle_stop(_signum: int, _frame: Any) -> None:
            nonlocal stop_requested
            stop_requested = True
            logger.info("Shutdown signal received; stopping worker loop after current tick.")

        prev_sigterm = None
        prev_sigint = None
        try:
            prev_sigterm = signal.signal(signal.SIGTERM, _handle_stop)
            prev_sigint = signal.signal(signal.SIGINT, _handle_stop)
        except ValueError:
            # Signal handlers can only be registered on the main thread.
            pass

        iterations = 0
        scheduler = WorkflowSchedulerService()
        try:
            while not stop_requested and (max_iterations is None or iterations < max_iterations):
                iterations += 1
                processed: Any = None
                db = SessionLocal()
                try:
                    self._record_queue_metrics(db)
                    scheduler.run_tick(db)
                    processed = self.run_once(db)
                    if processed is None:
                        processed = self.run_workflow_step_once(db)
                except Exception:
                    db.rollback()
                    logger.exception(
                        "Worker loop iteration %d failed; rolling back and retrying after backoff.",
                        iterations,
                    )
                    if max_iterations is not None and iterations >= max_iterations:
                        raise
                    if not stop_requested:
                        time.sleep(poll_interval_seconds)
                    continue
                finally:
                    db.close()
                if processed is None and not stop_requested:
                    time.sleep(poll_interval_seconds)
        finally:
            shutdown_langfuse()
            shutdown_telemetry()
            if prev_sigterm is not None:
                signal.signal(signal.SIGTERM, prev_sigterm)
            if prev_sigint is not None:
                signal.signal(signal.SIGINT, prev_sigint)

    @staticmethod
    def _record_queue_metrics(db: Session) -> None:
        """Best-effort queue depth & oldest pending age gauge update (never fails the worker)."""
        try:
            row = db.execute(
                select(
                    func.count(AutonomousExecutionJob.id),
                    func.min(AutonomousExecutionJob.created_at),
                ).where(AutonomousExecutionJob.status == "queued")
            ).one()
            pending_count = int(row[0] or 0)
            oldest = row[1]
            age_seconds = 0.0
            if oldest is not None:
                oldest_utc = oldest if oldest.tzinfo is not None else oldest.replace(tzinfo=UTC)
                age_seconds = max(0.0, (datetime.now(UTC) - oldest_utc).total_seconds())
            record_worker_queue_snapshot(
                pending_count=pending_count,
                oldest_pending_age_seconds=age_seconds,
                queue_name="execution",
            )
        except Exception:
            pass

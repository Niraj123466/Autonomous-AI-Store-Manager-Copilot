"""Dedicated PostgreSQL-backed background worker for Feature 006 (ADR-031)."""

import logging
import os
import signal
import socket
import time
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db import security_context
from app.db.session import SessionLocal
from app.models.autonomous_execution import AutonomousExecutionJob
from app.models.workflow import WorkflowExecutionStep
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
            self._exec_service.process_claimed_job(
                db,
                job=claimed,
                worker_id=self.worker_id,
                actor_role="system_worker",
            )
            db.commit()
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
            step = WorkflowStepRunner(db, settings=self._settings).run_claimed_step(
                step_id,
                worker_id=self.worker_id,
                actor_role="system_worker",
            )
            db.commit()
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
            if prev_sigterm is not None:
                signal.signal(signal.SIGTERM, prev_sigterm)
            if prev_sigint is not None:
                signal.signal(signal.SIGINT, prev_sigint)

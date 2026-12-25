"""WorkflowStepRunner executing claimed steps via CapabilityExecutionService (Phase 3 C.3)."""

import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.models.capability import CapabilityVersion
from app.models.h_approval_request import HApprovalRequest
from app.models.workflow import WorkflowExecution, WorkflowExecutionStep
from app.observability.propagation import strip_trace_context
from app.services.capability_execution_service import (
    CapabilityExecutionError,
    CapabilityExecutionService,
)
from app.services.capability_registry_service import CapabilityRegistryError
from app.services.workflow_dag_advancer import WorkflowDAGAdvancer
from app.services.workflow_expression import (
    SafeExpressionError,
    evaluate_expression,
    resolve_input_mapping,
)


class WorkflowStepRunner:
    """Executes a single worker-claimed WorkflowExecutionStep."""

    def __init__(
        self,
        db: Session,
        *,
        settings: Settings | None = None,
    ) -> None:
        self.db = db
        self._settings = settings or get_settings()
        self._exec_service = CapabilityExecutionService(db, settings=self._settings)
        self._advancer = WorkflowDAGAdvancer(db)

    def run_claimed_step(
        self,
        step_id: uuid.UUID,
        *,
        worker_id: str,
        actor_role: str = "system_worker",
    ) -> WorkflowExecutionStep:
        """Execute a claimed ('running') step and advance the workflow DAG."""
        step = self.db.execute(
            select(WorkflowExecutionStep)
            .where(WorkflowExecutionStep.id == step_id)
            .execution_options(populate_existing=True)
        ).scalar_one_or_none()
        if step is None:
            raise RuntimeError(f"Claimed workflow step {step_id} not found.")
        if step.status != "running":
            return step

        execution = self.db.get(WorkflowExecution, step.workflow_execution_id)
        if execution is None:
            raise RuntimeError(f"Parent workflow_execution {step.workflow_execution_id} not found.")

        all_steps = list(
            self.db.execute(
                select(WorkflowExecutionStep).where(
                    WorkflowExecutionStep.workflow_execution_id == execution.id
                )
            )
            .scalars()
            .all()
        )
        eval_ctx: dict[str, Any] = {
            "input": strip_trace_context(execution.input_context_json),
            "steps": {
                s.step_key: {"output": dict(s.output_json or {}), "status": s.status}
                for s in all_steps
                if s.status == "completed"
            },
            "context": {
                "organization_id": str(execution.organization_id),
                "store_id": str(execution.store_id),
                "execution_id": str(execution.id),
                "sim_time": execution.triggered_at_sim_time.isoformat(),
                "worker_id": worker_id,
            },
        }

        now = datetime.now(UTC)
        snap = dict(step.step_spec_snapshot_json or {})

        if step.step_type == "condition":
            expr = snap.get("condition", snap.get("when"))
            if expr is None:
                return self._fail_step(
                    step,
                    execution.id,
                    error_code="MISSING_CONDITION_EXPRESSION",
                    error_summary="Condition step has no expression in snapshot.",
                    now=now,
                )
            try:
                result = bool(evaluate_expression(expr, eval_ctx))
            except SafeExpressionError as exc:
                return self._fail_step(
                    step,
                    execution.id,
                    error_code="EXPRESSION_EVALUATION_ERROR",
                    error_summary=str(exc),
                    now=now,
                )
            step.output_json = {"result": result}
            step.status = "completed"
            step.lease_owner = None
            step.lease_expires_at = None
            step.completed_at = now
            step.updated_at = now
            self.db.flush()
            self._advancer.advance(execution.id)
            return step

        # Capability step
        cap_key = step.capability_key or snap.get("capability_key")
        if not isinstance(cap_key, str) or not cap_key:
            return self._fail_step(
                step,
                execution.id,
                error_code="MISSING_CAPABILITY_KEY",
                error_summary="Capability step is missing capability_key.",
                now=now,
            )

        mapping = snap.get("input_mapping", {})
        if not isinstance(mapping, dict):
            return self._fail_step(
                step,
                execution.id,
                error_code="INVALID_INPUT_MAPPING",
                error_summary="Capability step input_mapping must be a dict.",
                now=now,
            )

        try:
            resolved_args = resolve_input_mapping(mapping, eval_ctx)
        except SafeExpressionError as exc:
            return self._fail_step(
                step,
                execution.id,
                error_code="INPUT_MAPPING_ERROR",
                error_summary=str(exc),
                now=now,
            )

        step.input_json = resolved_args
        self.db.flush()

        try:
            cap_result = self._exec_service.invoke(
                capability_key=cap_key,
                organization_id=step.organization_id,
                store_id=step.store_id,
                scope_mode="store",
                actor_user_id=None,
                actor_role=actor_role,
                channel="autonomous_worker",
                arguments=resolved_args,
                idempotency_key=step.idempotency_key,
                confirmed_by_user=False,
                evaluated_at_utc=execution.triggered_at_sim_time,
                approved_h_approval_id=step.h_approval_request_id,
            )
        except (CapabilityRegistryError, CapabilityExecutionError) as exc:
            return self._handle_invocation_exception(step, execution.id, snap, exc, now)
        except Exception as exc:
            return self._handle_invocation_exception(step, execution.id, snap, exc, now)

        step.capability_version_id = cap_result.capability_version_id
        step.policy_evaluation_id = cap_result.policy_evaluation_id

        if cap_result.status == "completed":
            step.output_json = json.loads(json.dumps(cap_result.output or {}, default=str))
            step.status = "completed"
            step.lease_owner = None
            step.lease_expires_at = None
            step.completed_at = now
            step.updated_at = now
            self.db.flush()
            self._advancer.advance(execution.id)
            return step

        if cap_result.status == "awaiting_h_approval":
            step.h_approval_request_id = cap_result.h_approval_request_id
            if cap_result.h_approval_request_id is not None:
                approval = self.db.get(HApprovalRequest, cap_result.h_approval_request_id)
                if approval is not None:
                    approval.workflow_execution_step_id = step.id
                    approval.updated_at = now
            step.status = "awaiting_approval"
            step.lease_owner = None
            step.lease_expires_at = None
            step.updated_at = now
            self.db.flush()
            self._advancer.advance(execution.id)
            return step

        return self._fail_step(
            step,
            execution.id,
            error_code=cap_result.reason_code,
            error_summary=cap_result.explanation,
            now=now,
        )

    def _fail_step(
        self,
        step: WorkflowExecutionStep,
        execution_id: uuid.UUID,
        *,
        error_code: str,
        error_summary: str,
        now: datetime,
    ) -> WorkflowExecutionStep:
        step.status = "failed"
        step.error_code = error_code[:64]
        step.error_summary = error_summary
        step.lease_owner = None
        step.lease_expires_at = None
        step.completed_at = now
        step.updated_at = now
        self.db.flush()
        self._advancer.advance(execution_id)
        return step

    def _handle_invocation_exception(
        self,
        step: WorkflowExecutionStep,
        execution_id: uuid.UUID,
        snap: dict[str, Any],
        exc: Exception,
        now: datetime,
    ) -> WorkflowExecutionStep:
        is_non_idem_write = False
        if step.capability_version_id is not None:
            cv = self.db.get(CapabilityVersion, step.capability_version_id)
            if (
                cv is not None
                and cv.rw_classification == "write"
                and cv.idempotency_mode == "non_idempotent"
            ):
                is_non_idem_write = True

        if is_non_idem_write:
            step.status = "reconciliation_required"
            step.error_code = type(exc).__name__[:64]
            step.error_summary = str(exc)[:500]
            step.lease_owner = None
            step.lease_expires_at = None
            step.updated_at = now
            self.db.flush()
            self._advancer.advance(execution_id)
            return step

        if step.attempt_count < step.max_retries:
            retry_cfg = snap.get("retry_policy") or {}
            base_sec = int(
                retry_cfg.get(
                    "backoff_seconds",
                    self._settings.execution_worker_backoff_base_seconds,
                )
            )
            delay = base_sec * (2**step.attempt_count)
            step.attempt_count += 1
            step.status = "queued"
            step.next_retry_at = now + timedelta(seconds=delay)
            step.lease_owner = None
            step.lease_expires_at = None
            step.error_code = type(exc).__name__[:64]
            step.error_summary = str(exc)[:500]
            step.updated_at = now
            self.db.flush()
            return step

        return self._fail_step(
            step,
            execution_id,
            error_code=type(exc).__name__[:64],
            error_summary=str(exc)[:500],
            now=now,
        )

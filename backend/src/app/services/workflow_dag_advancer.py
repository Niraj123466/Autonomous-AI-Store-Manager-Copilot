"""Deterministic WorkflowDAGAdvancer for step scheduling and lifecycle state (Phase 3 C.3)."""

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.workflow import WorkflowDefinition, WorkflowExecution, WorkflowExecutionStep
from app.services.workflow_expression import SafeExpressionError, evaluate_expression

_TERMINAL_EXECUTION_STATUSES = frozenset(
    {"completed", "failed", "cancelled", "reconciliation_required"}
)
_TERMINAL_STEP_STATUSES = frozenset({"completed", "skipped", "failed", "cancelled"})
_ACTIVE_STEP_STATUSES = frozenset({"queued", "running"})


class WorkflowDAGAdvancer:
    """Evaluates DAG dependencies, conditions, and parallelism to queue eligible steps."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def advance(self, workflow_execution_id: uuid.UUID) -> WorkflowExecution:
        """Lock parent execution, advance DAG state deterministically, and update status."""
        execution = self.db.execute(
            select(WorkflowExecution)
            .where(WorkflowExecution.id == workflow_execution_id)
            .with_for_update()
        ).scalar_one()

        if execution.status in _TERMINAL_EXECUTION_STATUSES:
            return execution

        wf_def = self.db.get(WorkflowDefinition, execution.workflow_definition_id)
        max_parallel = wf_def.max_parallel_steps if wf_def is not None else 4

        steps = list(
            self.db.execute(
                select(WorkflowExecutionStep)
                .where(WorkflowExecutionStep.workflow_execution_id == execution.id)
                .order_by(
                    WorkflowExecutionStep.created_at.asc(),
                    WorkflowExecutionStep.step_key.asc(),
                )
                .with_for_update()
            )
            .scalars()
            .all()
        )
        steps_by_key: dict[str, WorkflowExecutionStep] = {s.step_key: s for s in steps}
        now = datetime.now(UTC)

        # Identify fallback target step keys so they are not auto-queued unless primary fails
        fallback_targets: set[str] = set()
        for s in steps:
            snap = s.step_spec_snapshot_json or {}
            if snap.get("on_failure") == "fallback" and isinstance(
                snap.get("fallback_step_key"), str
            ):
                fallback_targets.add(snap["fallback_step_key"])

        # 1. Handle failed steps (fail_fast vs fallback vs continue_on_error)
        for s in steps:
            if s.status != "failed":
                continue
            snap = s.step_spec_snapshot_json or {}
            on_failure = snap.get("on_failure", "fail_fast")
            if on_failure == "fallback":
                fb_key = snap.get("fallback_step_key")
                fb_step = steps_by_key.get(str(fb_key)) if fb_key else None
                if fb_step is not None and fb_step.status == "pending":
                    fb_step.status = "queued"
                    fb_step.updated_at = now
                elif fb_step is not None and fb_step.status == "failed":
                    return self._fail_execution(execution, steps, s, now)
            elif on_failure == "fail_fast":
                return self._fail_execution(execution, steps, s, now)

        # 2. Propagate skipped branches and queue ready steps up to max_parallel_steps
        changed = True
        while changed:
            changed = False
            eval_ctx = self._build_eval_context(execution, steps)
            active_count = sum(1 for s in steps if s.status in _ACTIVE_STEP_STATUSES)

            for s in steps:
                if s.status != "pending":
                    continue
                if s.step_key in fallback_targets:
                    continue

                snap = s.step_spec_snapshot_json or {}
                deps = snap.get("depends_on", [])
                join_mode = snap.get("join_mode", "all_done")
                allow_failed_dep = bool(snap.get("allow_failed_dependency", False))

                dep_steps = [steps_by_key[d] for d in deps if d in steps_by_key]
                if any(d.status not in _TERMINAL_STEP_STATUSES for d in dep_steps):
                    continue

                if join_mode == "all_done":
                    if any(d.status == "skipped" for d in dep_steps):
                        self._mark_skipped(s, "dependency_skipped", now)
                        changed = True
                        continue
                    if any(d.status == "failed" for d in dep_steps) and not allow_failed_dep:
                        self._mark_skipped(s, "dependency_failed", now)
                        changed = True
                        continue
                else:  # any_completed
                    if dep_steps and not any(d.status == "completed" for d in dep_steps):
                        self._mark_skipped(s, "no_dependency_completed", now)
                        changed = True
                        continue

                when_expr = snap.get("when")
                if when_expr is not None:
                    try:
                        cond_ok = bool(evaluate_expression(when_expr, eval_ctx))
                    except SafeExpressionError as exc:
                        s.status = "failed"
                        s.error_code = "EXPRESSION_EVALUATION_ERROR"
                        s.error_summary = str(exc)
                        s.completed_at = now
                        s.updated_at = now
                        if snap.get("on_failure", "fail_fast") == "fail_fast":
                            return self._fail_execution(execution, steps, s, now)
                        changed = True
                        continue
                    if not cond_ok:
                        self._mark_skipped(s, "condition_not_met", now)
                        changed = True
                        continue

                if active_count < max_parallel:
                    s.status = "queued"
                    s.updated_at = now
                    active_count += 1
                    changed = True

        # 3. Recompute parent execution status
        if any(s.status == "reconciliation_required" for s in steps) and not any(
            s.status in _ACTIVE_STEP_STATUSES for s in steps
        ):
            execution.status = "reconciliation_required"
        elif any(s.status == "awaiting_approval" for s in steps) and not any(
            s.status in _ACTIVE_STEP_STATUSES for s in steps
        ):
            execution.status = "awaiting_approval"
        elif all(s.status in _TERMINAL_STEP_STATUSES for s in steps):
            execution.status = "completed"
            execution.completed_at = now
            execution.output_result_json = {
                "steps": {
                    s.step_key: s.output_json
                    for s in steps
                    if s.status == "completed" and s.output_json is not None
                }
            }
        elif any(s.status == "running" for s in steps) or execution.started_at is not None:
            execution.status = "running"
        else:
            execution.status = "queued"

        execution.updated_at = now
        self.db.flush()
        return execution

    @staticmethod
    def _mark_skipped(step: WorkflowExecutionStep, reason: str, now: datetime) -> None:
        step.status = "skipped"
        step.output_json = {"skipped_reason": reason}
        step.completed_at = now
        step.updated_at = now

    def _fail_execution(
        self,
        execution: WorkflowExecution,
        steps: list[WorkflowExecutionStep],
        failed_step: WorkflowExecutionStep,
        now: datetime,
    ) -> WorkflowExecution:
        for s in steps:
            if s.status in {"pending", "queued"}:
                s.status = "cancelled"
                s.completed_at = now
                s.updated_at = now
        execution.status = "failed"
        execution.error_code = failed_step.error_code or "STEP_FAILED"
        execution.error_summary = (
            failed_step.error_summary or f"Step '{failed_step.step_key}' failed."
        )
        execution.completed_at = now
        execution.updated_at = now
        self.db.flush()
        return execution

    @staticmethod
    def _build_eval_context(
        execution: WorkflowExecution, steps: list[WorkflowExecutionStep]
    ) -> dict[str, Any]:
        return {
            "input": dict(execution.input_context_json or {}),
            "steps": {
                s.step_key: {"output": dict(s.output_json or {}), "status": s.status}
                for s in steps
                if s.status == "completed"
            },
            "context": {
                "organization_id": str(execution.organization_id),
                "store_id": str(execution.store_id),
                "execution_id": str(execution.id),
                "sim_time": execution.triggered_at_sim_time.isoformat(),
            },
        }

"""Workflow definition lifecycle, manual execution, and cancellation service (Phase 3 C.4)."""

import hashlib
import json
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.adapters.exceptions import SimulatedSystemError
from app.core.deps import AuthenticatedContext
from app.models.activity import ActivityVersion
from app.models.h_approval_request import HApprovalRequest
from app.models.store import Store
from app.models.workflow import WorkflowDefinition, WorkflowExecution, WorkflowExecutionStep
from app.observability.propagation import inject_trace_context
from app.repositories.workflow_repository import WorkflowRepository
from app.services import audit_service, simulated_clock_service
from app.services.workflow_dag_advancer import WorkflowDAGAdvancer
from app.services.workflow_validator import WorkflowValidationResult, WorkflowValidator


class WorkflowNotFoundError(SimulatedSystemError):
    """Raised when a workflow definition, trigger, or execution is not found."""

    def __init__(self, message: str = "Workflow resource not found.") -> None:
        super().__init__(
            code="WORKFLOW_NOT_FOUND",
            message=message,
            status_code=status.HTTP_404_NOT_FOUND,
        )


class WorkflowForbiddenError(SimulatedSystemError):
    """Raised on cross-tenant/cross-store or RBAC violation."""

    def __init__(self, message: str = "Operation forbidden.") -> None:
        super().__init__(
            code="WORKFLOW_FORBIDDEN",
            message=message,
            status_code=status.HTTP_403_FORBIDDEN,
        )


class WorkflowValidationAPIError(SimulatedSystemError):
    """Raised when workflow or trigger configuration fails validation."""

    def __init__(self, message: str, details: Any = None) -> None:
        super().__init__(
            code="WORKFLOW_VALIDATION_ERROR",
            message=message,
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            details=details,
        )


class WorkflowConflictError(SimulatedSystemError):
    """Raised on state conflicts, duplicate versions, or active concurrency locks."""

    def __init__(self, message: str) -> None:
        super().__init__(
            code="WORKFLOW_CONFLICT",
            message=message,
            status_code=status.HTTP_409_CONFLICT,
        )


def compute_workflow_spec_hash(
    *,
    steps_spec_json: list[dict[str, Any]],
    retry_policy_json: dict[str, Any],
    max_parallel_steps: int,
    schema_version: int = 1,
) -> str:
    """Compute canonical SHA-256 hash of workflow DAG content."""
    payload = json.dumps(
        {
            "schema_version": schema_version,
            "max_parallel_steps": max_parallel_steps,
            "retry_policy_json": retry_policy_json,
            "steps_spec_json": steps_spec_json,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class WorkflowService:
    """Manages workflow definitions, validation, publishing, manual runs, and cancellation."""

    def __init__(self, db: Session) -> None:
        self.db = db
        self.repo = WorkflowRepository(db)

    @staticmethod
    def _assert_scope_read(
        ctx: AuthenticatedContext, *, organization_id: uuid.UUID | None, store_id: uuid.UUID | None
    ) -> None:
        if organization_id is None:
            return
        if organization_id != ctx.organization_id:
            raise WorkflowForbiddenError("Cross-organization workflow access is forbidden.")
        if ctx.role != "Administrator" and store_id is not None and store_id != ctx.store_id:
            raise WorkflowForbiddenError("Cross-store workflow access is forbidden.")

    @staticmethod
    def _assert_scope_write(
        ctx: AuthenticatedContext, *, organization_id: uuid.UUID | None, store_id: uuid.UUID | None
    ) -> None:
        if organization_id is None or organization_id != ctx.organization_id:
            raise WorkflowForbiddenError("Cannot modify global or cross-organization workflows.")
        if ctx.role != "Administrator" and (store_id is None or store_id != ctx.store_id):
            raise WorkflowForbiddenError(
                "Managers can only modify workflows scoped to their assigned store."
            )

    def _validate_store_belongs_to_org(
        self, *, organization_id: uuid.UUID, store_id: uuid.UUID | None
    ) -> None:
        if store_id is None:
            return
        store = self.db.get(Store, store_id)
        if store is None or store.organization_id != organization_id:
            raise WorkflowValidationAPIError("Invalid store_id for organization.")

    def list_definitions(
        self,
        ctx: AuthenticatedContext,
        *,
        store_id: uuid.UUID | None = None,
        workflow_key: str | None = None,
        wf_status: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[WorkflowDefinition]:
        effective_store = store_id if ctx.role == "Administrator" else ctx.store_id
        if ctx.role != "Administrator" and store_id is not None and store_id != ctx.store_id:
            raise WorkflowForbiddenError("Cross-store workflow access is forbidden.")
        rows = self.repo.list_definitions(
            organization_id=ctx.organization_id,
            store_id=effective_store,
            workflow_key=workflow_key,
            status=wf_status,
        )
        return rows[offset : offset + limit]

    def get_definition(
        self, ctx: AuthenticatedContext, workflow_id: uuid.UUID
    ) -> WorkflowDefinition:
        wf = self.repo.get_definition_by_id(workflow_id)
        if wf is None:
            raise WorkflowNotFoundError("Workflow definition not found.")
        self._assert_scope_read(ctx, organization_id=wf.organization_id, store_id=wf.store_id)
        return wf

    def create_draft(
        self,
        ctx: AuthenticatedContext,
        *,
        workflow_key: str,
        steps_spec_json: list[dict[str, Any]],
        retry_policy_json: dict[str, Any] | None = None,
        max_parallel_steps: int = 4,
        store_id: uuid.UUID | None = None,
        activity_version_id: uuid.UUID | None = None,
    ) -> WorkflowDefinition:
        if ctx.role != "Administrator" and store_id is not None and store_id != ctx.store_id:
            raise WorkflowForbiddenError(
                "Managers can only create workflows scoped to their assigned store."
            )
        target_store = store_id if ctx.role == "Administrator" else ctx.store_id
        self._assert_scope_write(
            ctx, organization_id=ctx.organization_id, store_id=target_store
        )
        self._validate_store_belongs_to_org(
            organization_id=ctx.organization_id, store_id=target_store
        )
        if activity_version_id is not None:
            act_ver = self.db.get(ActivityVersion, activity_version_id)
            if act_ver is None or act_ver.organization_id != ctx.organization_id:
                raise WorkflowValidationAPIError("Invalid activity_version_id.")

        existing = self.repo.list_definitions(
            organization_id=ctx.organization_id,
            store_id=target_store,
            workflow_key=workflow_key,
        )
        next_ver = max((d.version_number for d in existing), default=0) + 1
        retry_cfg = dict(retry_policy_json or {})
        spec_hash = compute_workflow_spec_hash(
            steps_spec_json=steps_spec_json,
            retry_policy_json=retry_cfg,
            max_parallel_steps=max_parallel_steps,
        )
        wf = WorkflowDefinition(
            organization_id=ctx.organization_id,
            store_id=target_store,
            workflow_key=workflow_key,
            version_number=next_ver,
            activity_version_id=activity_version_id,
            status="draft",
            steps_spec_json=steps_spec_json,
            retry_policy_json=retry_cfg,
            max_parallel_steps=max_parallel_steps,
            spec_hash=spec_hash,
            created_by_user_id=ctx.user_id,
        )
        try:
            self.repo.create_definition(wf)
        except IntegrityError as exc:
            raise WorkflowConflictError("Workflow version already exists.") from exc

        audit_service.record_event(
            self.db,
            event_type="workflow.definition.draft_created",
            outcome="success",
            visibility_scope="store_policy_permitted",
            organization_id=ctx.organization_id,
            store_id=target_store,
            actor_user_id=ctx.user_id,
            actor_role=ctx.role,
            target_type="workflow_definition",
            target_id=str(wf.id),
            details={"workflow_key": workflow_key, "version_number": next_ver},
        )
        return wf

    def validate_definition(
        self, ctx: AuthenticatedContext, workflow_id: uuid.UUID
    ) -> WorkflowValidationResult:
        wf = self.get_definition(ctx, workflow_id)
        return WorkflowValidator(self.db).validate(
            wf.steps_spec_json,
            organization_id=ctx.organization_id,
            store_id=wf.store_id or ctx.store_id,
            max_parallel_steps=wf.max_parallel_steps,
            retry_policy=wf.retry_policy_json,
        )

    def publish_definition(
        self, ctx: AuthenticatedContext, workflow_id: uuid.UUID
    ) -> WorkflowDefinition:
        wf = self.get_definition(ctx, workflow_id)
        self._assert_scope_write(ctx, organization_id=wf.organization_id, store_id=wf.store_id)
        if wf.status != "draft":
            raise WorkflowConflictError(
                f"Only draft workflows can be published (current status='{wf.status}')."
            )

        res = WorkflowValidator(self.db).validate(
            wf.steps_spec_json,
            organization_id=ctx.organization_id,
            store_id=wf.store_id or ctx.store_id,
            max_parallel_steps=wf.max_parallel_steps,
            retry_policy=wf.retry_policy_json,
        )
        if not res.is_valid:
            raise WorkflowValidationAPIError(
                "Workflow failed validation before publish.", details={"errors": res.errors}
            )

        now = datetime.now(UTC)
        wf.spec_hash = compute_workflow_spec_hash(
            steps_spec_json=wf.steps_spec_json,
            retry_policy_json=wf.retry_policy_json,
            max_parallel_steps=wf.max_parallel_steps,
            schema_version=wf.schema_version,
        )
        wf.status = "published"
        wf.published_by_user_id = ctx.user_id
        wf.published_at = now
        wf.updated_at = now
        self.db.flush()

        audit_service.record_event(
            self.db,
            event_type="workflow.definition.published",
            outcome="success",
            visibility_scope="store_policy_permitted",
            organization_id=ctx.organization_id,
            store_id=wf.store_id,
            actor_user_id=ctx.user_id,
            actor_role=ctx.role,
            target_type="workflow_definition",
            target_id=str(wf.id),
            details={"workflow_key": wf.workflow_key, "version_number": wf.version_number},
        )
        return wf

    def set_definition_status(
        self, ctx: AuthenticatedContext, workflow_id: uuid.UUID, *, target_status: str
    ) -> WorkflowDefinition:
        wf = self.get_definition(ctx, workflow_id)
        self._assert_scope_write(ctx, organization_id=wf.organization_id, store_id=wf.store_id)
        if wf.status == "draft" and target_status == "disabled":
            raise WorkflowConflictError("Cannot disable an unpublished draft workflow.")
        if wf.status == "archived":
            raise WorkflowConflictError("Archived workflows cannot be modified.")
        wf.status = target_status
        wf.updated_at = datetime.now(UTC)
        self.db.flush()
        audit_service.record_event(
            self.db,
            event_type=f"workflow.definition.{target_status}",
            outcome="success",
            visibility_scope="store_policy_permitted",
            organization_id=ctx.organization_id,
            store_id=wf.store_id,
            actor_user_id=ctx.user_id,
            actor_role=ctx.role,
            target_type="workflow_definition",
            target_id=str(wf.id),
        )
        return wf

    def instantiate_execution(
        self,
        *,
        workflow_definition: WorkflowDefinition,
        organization_id: uuid.UUID,
        store_id: uuid.UUID,
        trigger_type: str,
        idempotency_key: str,
        input_context: dict[str, Any] | None = None,
        workflow_trigger_id: uuid.UUID | None = None,
        activity_definition_id: uuid.UUID | None = None,
        triggered_by_user_id: uuid.UUID | None = None,
        concurrency_key: str | None = None,
    ) -> tuple[WorkflowExecution, bool]:
        """Pin published workflow version, create execution + steps, and advance initial DAG."""
        if workflow_definition.status != "published":
            raise WorkflowConflictError(
                f"Workflow '{workflow_definition.workflow_key}' is not published "
                f"(status='{workflow_definition.status}')."
            )

        existing = self.repo.get_execution_by_idempotency(
            organization_id=organization_id,
            store_id=store_id,
            idempotency_key=idempotency_key,
        )
        if existing is not None:
            return existing, True

        sim_time = simulated_clock_service.get_current_time(self.db, store_id)
        exe = WorkflowExecution(
            organization_id=organization_id,
            store_id=store_id,
            activity_definition_id=activity_definition_id,
            activity_version_id=workflow_definition.activity_version_id,
            workflow_definition_id=workflow_definition.id,
            workflow_trigger_id=workflow_trigger_id,
            trigger_type=trigger_type,
            triggered_by_user_id=triggered_by_user_id,
            idempotency_key=idempotency_key,
            concurrency_key=concurrency_key,
            status="queued",
            input_context_json=inject_trace_context(input_context),
            triggered_at_sim_time=sim_time,
        )
        try:
            with self.db.begin_nested():
                self.repo.create_execution(exe)
                for spec in workflow_definition.steps_spec_json:
                    retry_cfg = (
                        spec.get("retry_policy") or workflow_definition.retry_policy_json or {}
                    )
                    step = WorkflowExecutionStep(
                        organization_id=organization_id,
                        store_id=store_id,
                        workflow_execution_id=exe.id,
                        step_key=str(spec["step_key"]),
                        step_type=str(spec["step_type"]),
                        capability_key=spec.get("capability_key"),
                        status="pending",
                        max_retries=int(retry_cfg.get("max_retries", 0)),
                        idempotency_key=f"wf:{exe.id}:step:{spec['step_key']}",
                        step_spec_snapshot_json=dict(spec),
                    )
                    self.repo.create_step(step)
        except IntegrityError as exc:
            existing_after = self.repo.get_execution_by_idempotency(
                organization_id=organization_id,
                store_id=store_id,
                idempotency_key=idempotency_key,
            )
            if existing_after is not None:
                return existing_after, True
            raise WorkflowConflictError(
                "An active workflow execution already holds this concurrency_key."
            ) from exc

        WorkflowDAGAdvancer(self.db).advance(exe.id)
        return exe, False

    def start_manual_execution(
        self,
        ctx: AuthenticatedContext,
        workflow_id: uuid.UUID,
        *,
        store_id: uuid.UUID | None = None,
        input_context: dict[str, Any] | None = None,
        idempotency_key: str | None = None,
        concurrency_key: str | None = None,
    ) -> tuple[WorkflowExecution, bool]:
        wf = self.get_definition(ctx, workflow_id)
        if ctx.role != "Administrator" and store_id is not None and store_id != ctx.store_id:
            raise WorkflowForbiddenError(
                "Managers can only create workflows scoped to their assigned store."
            )
        target_store = store_id if ctx.role == "Administrator" else ctx.store_id
        if target_store is None:
            raise WorkflowValidationAPIError("store_id is required to run a workflow.")
        if ctx.role != "Administrator" and target_store != ctx.store_id:
            raise WorkflowForbiddenError("Cannot start workflow execution for another store.")
        self._validate_store_belongs_to_org(
            organization_id=ctx.organization_id, store_id=target_store
        )

        idem = idempotency_key or f"manual:{wf.id}:{uuid.uuid4()}"
        exe, deduplicated = self.instantiate_execution(
            workflow_definition=wf,
            organization_id=ctx.organization_id,
            store_id=target_store,
            trigger_type="manual",
            idempotency_key=idem,
            input_context=input_context,
            triggered_by_user_id=ctx.user_id,
            concurrency_key=concurrency_key,
        )
        if not deduplicated:
            audit_service.record_event(
                self.db,
                event_type="workflow.execution.manual_started",
                outcome="success",
                visibility_scope="store_policy_permitted",
                organization_id=ctx.organization_id,
                store_id=target_store,
                actor_user_id=ctx.user_id,
                actor_role=ctx.role,
                target_type="workflow_execution",
                target_id=str(exe.id),
                details={"workflow_definition_id": str(wf.id)},
            )
        return exe, deduplicated

    def list_executions(
        self,
        ctx: AuthenticatedContext,
        *,
        store_id: uuid.UUID | None = None,
        exec_status: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[WorkflowExecution]:
        effective_store = store_id if ctx.role == "Administrator" else ctx.store_id
        if ctx.role != "Administrator" and store_id is not None and store_id != ctx.store_id:
            raise WorkflowForbiddenError("Cross-store workflow execution access is forbidden.")
        return self.repo.list_executions(
            organization_id=ctx.organization_id,
            store_id=effective_store,
            status=exec_status,
            limit=limit,
            offset=offset,
        )

    def get_execution(
        self, ctx: AuthenticatedContext, execution_id: uuid.UUID
    ) -> WorkflowExecution:
        exe = self.repo.get_execution_by_id(execution_id)
        if exe is None:
            raise WorkflowNotFoundError("Workflow execution not found.")
        self._assert_scope_read(ctx, organization_id=exe.organization_id, store_id=exe.store_id)
        return exe

    def get_execution_step(
        self, ctx: AuthenticatedContext, execution_id: uuid.UUID, step_id: uuid.UUID
    ) -> WorkflowExecutionStep:
        exe = self.get_execution(ctx, execution_id)
        step = self.repo.get_step_by_id(step_id)
        if step is None or step.workflow_execution_id != exe.id:
            raise WorkflowNotFoundError("Workflow execution step not found.")
        return step

    def cancel_execution(
        self, ctx: AuthenticatedContext, execution_id: uuid.UUID, *, reason: str | None = None
    ) -> WorkflowExecution:
        exe = self.get_execution(ctx, execution_id)
        if exe.status in {"completed", "failed", "cancelled", "reconciliation_required"}:
            raise WorkflowConflictError(
                f"Cannot cancel workflow execution in terminal status '{exe.status}'."
            )

        now = datetime.now(UTC)
        steps = list(
            self.db.execute(
                select(WorkflowExecutionStep)
                .where(WorkflowExecutionStep.workflow_execution_id == exe.id)
                .with_for_update()
            )
            .scalars()
            .all()
        )
        for s in steps:
            if s.status in {"pending", "queued"}:
                s.status = "cancelled"
                s.completed_at = now
                s.updated_at = now
            elif s.status == "awaiting_approval":
                s.status = "cancelled"
                s.completed_at = now
                s.updated_at = now
                if s.h_approval_request_id is not None:
                    approval = self.db.get(HApprovalRequest, s.h_approval_request_id)
                    if approval is not None and approval.approval_status == "pending":
                        approval.approval_status = "cancelled"
                        approval.decision_reason = reason or "Workflow execution cancelled."
                        approval.updated_at = now

        exe.status = "cancelled"
        exe.error_code = "WORKFLOW_CANCELLED"
        exe.error_summary = reason or "Cancelled by user."
        exe.completed_at = now
        exe.updated_at = now
        self.db.flush()

        audit_service.record_event(
            self.db,
            event_type="workflow.execution.cancelled",
            outcome="success",
            visibility_scope="store_policy_permitted",
            organization_id=exe.organization_id,
            store_id=exe.store_id,
            actor_user_id=ctx.user_id,
            actor_role=ctx.role,
            target_type="workflow_execution",
            target_id=str(exe.id),
            details={"reason": reason},
        )
        return exe

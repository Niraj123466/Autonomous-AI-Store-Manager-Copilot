"""Reusable formal H-type approval service decoupled from LangGraph (T027, ADR-045)."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.exceptions import (
    CopilotForbiddenError,
    CopilotNotFoundError,
    CopilotValidationError,
    HApprovalConflictError,
)
from app.core.config import Settings, get_settings
from app.core.deps import AuthenticatedContext
from app.db import security_context
from app.models.action_proposal import ActionProposal
from app.models.autonomous_execution import AutonomousExecutionJob
from app.models.erp import PurchaseRequisition
from app.models.h_approval_request import HApprovalRequest
from app.models.policy_record import PolicyRecord
from app.models.wms import TransferRequest
from app.models.workflow import WorkflowExecution, WorkflowExecutionStep
from app.repositories.h_approval_repository import HApprovalRepository
from app.schemas.capability import compute_canonical_arguments_hash
from app.schemas.policy import PolicyActorContext, PolicyChannel, PolicyScopeContext
from app.services import audit_service
from app.services.capability_registry_service import (
    CapabilityRegistryError,
    CapabilityRegistryService,
)
from app.services.copilot_tool_executor import CopilotToolExecutor
from app.services.policy_context_builder import PolicyContextBuilder
from app.services.policy_engine import PolicyEngine
from app.services.workflow_dag_advancer import WorkflowDAGAdvancer


class HApprovalService:
    """Manages formal H-type approvals independently of chat confirmation and LangGraph."""

    def __init__(
        self,
        *,
        approval_repo: HApprovalRepository | None = None,
        executor: CopilotToolExecutor | None = None,
        settings: Settings | None = None,
    ) -> None:
        self._repo = approval_repo or HApprovalRepository()
        self._executor = executor or CopilotToolExecutor()
        self._settings = settings or get_settings()

    def resolve_ttl_minutes(
        self,
        db: Session,
        *,
        organization_id: uuid.UUID,
        store_id: uuid.UUID,
    ) -> int:
        """Resolve PolicyRecord-authoritative H-approval TTL minutes with Settings fallback."""
        store_pol = db.scalar(
            select(PolicyRecord).where(
                PolicyRecord.organization_id == organization_id,
                PolicyRecord.store_id == store_id,
                PolicyRecord.policy_key == "copilot.h_approval_ttl_minutes",
            )
        )
        if store_pol and isinstance(store_pol.policy_value_json.get("minutes"), int):
            return max(1, int(store_pol.policy_value_json["minutes"]))

        org_pol = db.scalar(
            select(PolicyRecord).where(
                PolicyRecord.organization_id == organization_id,
                PolicyRecord.store_id.is_(None),
                PolicyRecord.policy_key == "copilot.h_approval_ttl_minutes",
            )
        )
        if org_pol and isinstance(org_pol.policy_value_json.get("minutes"), int):
            return max(1, int(org_pol.policy_value_json["minutes"]))

        return self._settings.h_approval_ttl_minutes

    def create_approval_request(
        self,
        db: Session,
        *,
        organization_id: uuid.UUID,
        store_id: uuid.UUID,
        activity_code: str,
        source_channel: str,
        target_type: str,
        target_id: uuid.UUID,
        requested_by_user_id: uuid.UUID | None,
        payload: dict[str, Any],
        idempotency_key: str,
        capability_definition_id: uuid.UUID | None = None,
        capability_version_id: uuid.UUID | None = None,
        canonical_arguments_hash: str | None = None,
        policy_evaluation_id: uuid.UUID | None = None,
    ) -> HApprovalRequest:
        now = datetime.now(UTC)
        ttl_mins = self.resolve_ttl_minutes(
            db, organization_id=organization_id, store_id=store_id
        )
        approval = HApprovalRequest(
            organization_id=organization_id,
            store_id=store_id,
            activity_code=activity_code,
            source_channel=source_channel,
            target_type=target_type,
            target_id=target_id,
            requested_by_user_id=requested_by_user_id,
            payload_json=payload,
            capability_definition_id=capability_definition_id,
            capability_version_id=capability_version_id,
            canonical_arguments_hash=canonical_arguments_hash,
            policy_evaluation_id=policy_evaluation_id,
            idempotency_key=idempotency_key,
            approval_status="pending",
            execution_status="not_started",
            expires_at=now + timedelta(minutes=ttl_mins),
        )
        self._repo.create(db, approval)
        audit_service.record_event(
            db,
            event_type="copilot.h_approval.created",
            outcome="success",
            visibility_scope="store_policy_permitted",
            organization_id=organization_id,
            store_id=store_id,
            actor_user_id=requested_by_user_id,
            target_type="h_approval_request",
            target_id=str(approval.id),
            details={"activity_code": activity_code, "target_type": target_type},
        )
        return approval

    def list_approvals(
        self,
        db: Session,
        ctx: AuthenticatedContext,
        *,
        filter_store_id: uuid.UUID | None = None,
        approval_status: str | None = None,
        execution_status: str | None = None,
        activity_code: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[HApprovalRequest]:
        if ctx.role != "Administrator":
            if filter_store_id is not None and filter_store_id != ctx.store_id:
                self._audit_denied(db, ctx, target_id=None, reason="cross_store_h_approval_list")
                raise CopilotForbiddenError("Cross-store approval access is forbidden.")
            return self._repo.list_approvals(
                db,
                organization_id=ctx.organization_id,
                store_id=ctx.store_id,
                approval_status=approval_status,
                execution_status=execution_status,
                activity_code=activity_code,
                limit=limit,
                offset=offset,
            )
        return self._repo.list_approvals(
            db,
            organization_id=ctx.organization_id,
            store_id=filter_store_id,
            approval_status=approval_status,
            execution_status=execution_status,
            activity_code=activity_code,
            limit=limit,
            offset=offset,
        )

    def get_approval(
        self,
        db: Session,
        ctx: AuthenticatedContext,
        approval_id: uuid.UUID,
    ) -> HApprovalRequest:
        approval = self._repo.get_by_id(
            db, approval_id, organization_id=ctx.organization_id
        )
        if approval is None:
            raise CopilotNotFoundError("H-approval request not found.")
        if ctx.role != "Administrator" and approval.store_id != ctx.store_id:
            self._audit_denied(
                db, ctx, target_id=str(approval_id), reason="cross_store_h_approval_read"
            )
            raise CopilotForbiddenError("Cross-store approval access is forbidden.")
        return approval

    @staticmethod
    def _restore_security_context(db: Session, ctx: AuthenticatedContext) -> None:
        """Re-establish transaction-scoped RLS context after commit/rollback."""
        security_context.set_security_context(
            db,
            organization_id=ctx.organization_id,
            store_id=None if ctx.role == "Administrator" else ctx.store_id,
            actor_role=ctx.role,
            scope_mode="org_wide" if ctx.role == "Administrator" else "store",
            actor_user_id=ctx.user_id,
        )

    def _invalidate_approval(
        self,
        db: Session,
        ctx: AuthenticatedContext,
        approval: HApprovalRequest,
        *,
        reason: str,
    ) -> None:
        approval.approval_status = "invalidated"
        approval.updated_at = datetime.now(UTC)
        self._sync_linked_proposal_status(
            db, approval.id, "rejected", evidence={"invalidation_reason": reason}
        )
        self._sync_linked_workflow_step_status(
            db, approval.id, "invalidated", reason=reason
        )
        audit_service.record_event(
            db,
            event_type="h_approval.invalidated",
            outcome="denied",
            visibility_scope="admin_only",
            organization_id=approval.organization_id,
            store_id=approval.store_id,
            actor_user_id=ctx.user_id,
            actor_role=ctx.role,
            target_type="h_approval_request",
            target_id=str(approval.id),
            details={"reason": reason},
        )
        db.commit()

    def _verify_binding_and_reevaluate(
        self,
        db: Session,
        ctx: AuthenticatedContext,
        approval: HApprovalRequest,
    ) -> None:
        """Verify cryptographic binding and re-evaluate PolicyEngine before execution."""
        if approval.capability_definition_id is None:
            return

        if approval.canonical_arguments_hash is not None:
            current_hash = compute_canonical_arguments_hash(approval.payload_json)
            if current_hash != approval.canonical_arguments_hash:
                self._invalidate_approval(
                    db, ctx, approval, reason="canonical_arguments_hash_mismatch"
                )
                raise HApprovalConflictError(
                    "Approval invalidated: bound arguments have changed since request creation."
                )

        registry = CapabilityRegistryService(db)
        try:
            def_read, _ = registry.assert_executable(
                approval.capability_definition_id,
                version_id=approval.capability_version_id,
                store_id=approval.store_id,
                actor_role=ctx.role,
                actor_user_id=ctx.user_id,
            )
        except CapabilityRegistryError as exc:
            self._invalidate_approval(db, ctx, approval, reason=f"capability_invalid:{exc}")
            raise HApprovalConflictError(
                f"Approval invalidated: capability is no longer executable ({exc})."
            ) from exc

        if (
            approval.capability_version_id is not None
            and def_read.active_version_id != approval.capability_version_id
        ):
            self._invalidate_approval(db, ctx, approval, reason="capability_version_changed")
            raise HApprovalConflictError(
                "Approval invalidated: active capability version changed since approval request."
            )

        channel: PolicyChannel
        if approval.source_channel == "copilot":
            channel = "copilot"
        elif approval.source_channel == "autonomous_worker":
            channel = "autonomous_worker"
        else:
            channel = "api"
        req = PolicyContextBuilder(db).build_request(
            actor=PolicyActorContext(user_id=ctx.user_id, role=ctx.role),
            scope=PolicyScopeContext(
                organization_id=approval.organization_id,
                store_id=approval.store_id,
                scope_mode="store",
            ),
            channel=channel,
            capability_definition_id=approval.capability_definition_id,
            capability_version_id=approval.capability_version_id,
            validated_arguments=approval.payload_json,
        )
        decision, _ = PolicyEngine.evaluate_and_log(db, req)
        if decision.outcome == "DENY":
            self._invalidate_approval(
                db, ctx, approval, reason=f"policy_denied:{decision.reason_code}"
            )
            raise CopilotForbiddenError(
                f"Approval invalidated by policy re-evaluation: {decision.explanation}"
            )

    def approve_and_execute(
        self,
        db: Session,
        ctx: AuthenticatedContext,
        approval_id: uuid.UUID,
        *,
        reason: str | None = None,
    ) -> tuple[HApprovalRequest, bool]:
        """Formally approve an HApprovalRequest, commit approval first, then execute & verify."""
        approval = self.get_approval(db, ctx, approval_id)
        now = datetime.now(UTC)

        # If already completed, return idempotently without re-executing
        if approval.approval_status == "approved" and approval.execution_status == "completed":
            return approval, True

        self._verify_binding_and_reevaluate(db, ctx, approval)

        # Phase A: Persist formal approval decision BEFORE beginning execution
        if approval.approval_status == "pending":
            if approval.expires_at <= now:
                approval.approval_status = "expired"
                approval.updated_at = now
                self._sync_linked_proposal_status(db, approval.id, "expired")
                self._sync_linked_execution_job_status(db, approval.id, "expired")
                self._sync_linked_workflow_step_status(db, approval.id, "expired")
                db.commit()
                raise HApprovalConflictError("H-approval request has expired.")

            store_filter = None if ctx.role == "Administrator" else ctx.store_id
            claimed = self._repo.atomic_claim_approval(
                db,
                approval_id=approval.id,
                organization_id=ctx.organization_id,
                store_id=store_filter,
                decided_by_user_id=ctx.user_id,
                decision_reason=reason,
                now=now,
            )
            if claimed is None:
                db.refresh(approval)
                if approval.approval_status == "approved":
                    pass
                else:
                    raise HApprovalConflictError(
                        f"Cannot approve request in status '{approval.approval_status}'."
                    )
            else:
                approval = claimed
                audit_service.record_event(
                    db,
                    event_type="copilot.h_approval.approved",
                    outcome="success",
                    visibility_scope="store_policy_permitted",
                    organization_id=approval.organization_id,
                    store_id=approval.store_id,
                    actor_user_id=ctx.user_id,
                    actor_role=ctx.role,
                    target_type="h_approval_request",
                    target_id=str(approval.id),
                )
                # Commit formal approval decision before starting execution
                db.commit()
                self._restore_security_context(db, ctx)
                db.refresh(approval)
        elif approval.approval_status != "approved":
            raise HApprovalConflictError(
                f"Cannot execute request with approval_status '{approval.approval_status}'."
            )

        # Background-originated H-approvals transition linked AutonomousExecutionJob
        # or WorkflowExecutionStep from awaiting_approval -> queued for worker claiming.
        if approval.workflow_execution_step_id is not None:
            self._sync_linked_workflow_step_status(db, approval.id, "queued")
            db.refresh(approval)
            db.commit()
            return approval, approval.execution_status == "completed"

        if approval.source_channel == "autonomous_execution":
            self._sync_linked_execution_job_status(db, approval.id, "queued")
            db.refresh(approval)
            db.commit()
            return approval, approval.execution_status == "completed"

        # Phase B: Claim execution (supports recovery from not_started / failed / reconciliation)
        exec_claimed = self._repo.atomic_claim_execution(
            db,
            approval_id=approval.id,
            organization_id=ctx.organization_id,
            now=datetime.now(UTC),
        )
        if exec_claimed is None:
            db.refresh(approval)
            return approval, approval.execution_status == "completed"

        self._sync_linked_proposal_status(db, approval.id, "executing")
        # Commit 'executing' before external/domain execution (no open DB tx on remote)
        db.commit()
        self._restore_security_context(db, ctx)

        # Phase C: Execute and verify outcome in fresh transaction
        try:
            evidence = self._executor.execute_approved_h_action(
                db,
                store_id=exec_claimed.store_id,
                activity_code=exec_claimed.activity_code,
                target_type=exec_claimed.target_type,
                target_id=exec_claimed.target_id,
                idempotency_key=exec_claimed.idempotency_key,
                actor_user_id=ctx.user_id,
                actor_role=ctx.role,
                payload=exec_claimed.payload_json,
                organization_id=exec_claimed.organization_id,
            )
            done_at = datetime.now(UTC)
            exec_claimed.execution_status = "completed"
            exec_claimed.decision_evidence_json = evidence
            exec_claimed.executed_at = done_at
            exec_claimed.updated_at = done_at
            self._sync_linked_proposal_status(
                db, exec_claimed.id, "completed", evidence=evidence, completed_at=done_at
            )
            audit_service.record_event(
                db,
                event_type="copilot.h_approval.executed",
                outcome="success",
                visibility_scope="store_policy_permitted",
                organization_id=exec_claimed.organization_id,
                store_id=exec_claimed.store_id,
                actor_user_id=ctx.user_id,
                actor_role=ctx.role,
                target_type="h_approval_request",
                target_id=str(exec_claimed.id),
                details={"activity_code": exec_claimed.activity_code},
            )
            db.refresh(exec_claimed)
            db.commit()
            return exec_claimed, True
        except (CopilotForbiddenError, CopilotValidationError) as exc:
            new_exec_status = "blocked" if isinstance(exc, CopilotForbiddenError) else "failed"
            exec_claimed.execution_status = new_exec_status
            exec_claimed.decision_evidence_json = {"error": exc.message}
            exec_claimed.updated_at = datetime.now(UTC)
            self._sync_linked_proposal_status(
                db, exec_claimed.id, new_exec_status, evidence={"error": exc.message}
            )
            db.refresh(exec_claimed)
            db.commit()
            return exec_claimed, False
        except Exception as exc:
            db.rollback()
            self._restore_security_context(db, ctx)
            refreshed = self._repo.get_by_id(
                db, approval_id, organization_id=ctx.organization_id
            )
            if refreshed is not None:
                refreshed.execution_status = "reconciliation_required"
                refreshed.decision_evidence_json = {
                    "error": f"{type(exc).__name__}: {str(exc)[:200]}"
                }
                self._sync_linked_proposal_status(
                    db,
                    refreshed.id,
                    "reconciliation_required",
                    evidence={"error": f"{type(exc).__name__}: {str(exc)[:200]}"},
                )
                db.refresh(refreshed)
                db.commit()
                return refreshed, False
            raise

    def reject_approval(
        self,
        db: Session,
        ctx: AuthenticatedContext,
        approval_id: uuid.UUID,
        *,
        reason: str | None = None,
    ) -> HApprovalRequest:
        approval = self.get_approval(db, ctx, approval_id)
        if approval.approval_status != "pending":
            raise HApprovalConflictError(
                f"Cannot reject request with approval_status '{approval.approval_status}'."
            )
        now = datetime.now(UTC)
        approval.approval_status = "rejected"
        approval.decided_by_user_id = ctx.user_id
        approval.decision_reason = reason
        approval.decided_at = now
        approval.updated_at = now

        if approval.target_type == "purchase_requisition":
            req = db.get(PurchaseRequisition, approval.target_id)
            if req is not None and req.status == "pending":
                req.status = "rejected"
        elif approval.target_type == "transfer_request":
            tr = db.get(TransferRequest, approval.target_id)
            if tr is not None and tr.status == "pending":
                tr.status = "rejected"

        self._sync_linked_proposal_status(db, approval.id, "rejected", reason=reason)
        self._sync_linked_execution_job_status(db, approval.id, "rejected", reason=reason)
        self._sync_linked_workflow_step_status(db, approval.id, "rejected", reason=reason)
        audit_service.record_event(
            db,
            event_type="copilot.h_approval.rejected",
            outcome="success",
            visibility_scope="store_policy_permitted",
            organization_id=approval.organization_id,
            store_id=approval.store_id,
            actor_user_id=ctx.user_id,
            actor_role=ctx.role,
            target_type="h_approval_request",
            target_id=str(approval.id),
            details={"reason": reason},
        )
        db.refresh(approval)
        db.commit()
        return approval

    @staticmethod
    def _sync_linked_proposal_status(
        db: Session,
        approval_id: uuid.UUID,
        new_status: str,
        *,
        evidence: dict[str, Any] | None = None,
        reason: str | None = None,
        completed_at: datetime | None = None,
    ) -> None:
        proposal = db.scalar(
            select(ActionProposal).where(ActionProposal.h_approval_request_id == approval_id)
        )
        if proposal is None:
            return
        proposal.status = new_status
        if evidence is not None:
            proposal.verification_evidence_json = evidence
        if reason is not None:
            proposal.decision_reason = reason
        if completed_at is not None:
            proposal.completed_at = completed_at

    @staticmethod
    def _sync_linked_execution_job_status(
        db: Session,
        approval_id: uuid.UUID,
        new_status: str,
        *,
        reason: str | None = None,
    ) -> None:
        job = db.scalar(
            select(AutonomousExecutionJob).where(
                AutonomousExecutionJob.h_approval_request_id == approval_id
            )
        )
        if job is None:
            return
        if new_status == "queued":
            # Only transition awaiting_h_approval -> queued (idempotent on duplicate callbacks)
            if job.status == "awaiting_h_approval":
                job.status = "queued"
                job.lifecycle_stage = "execution"
                job.lease_owner = None
                job.lease_expires_at = None
                job.updated_at = datetime.now(UTC)
            return
        if new_status in {"rejected", "expired"} and job.status == "awaiting_h_approval":
            job.status = new_status
            job.error_code = f"H_APPROVAL_{new_status.upper()}"
            job.error_summary = reason or f"H-approval request {new_status}."
            job.updated_at = datetime.now(UTC)

    @staticmethod
    def _sync_linked_workflow_step_status(
        db: Session,
        approval_id: uuid.UUID,
        new_status: str,
        *,
        reason: str | None = None,
    ) -> None:
        step = db.scalar(
            select(WorkflowExecutionStep).where(
                WorkflowExecutionStep.h_approval_request_id == approval_id
            )
        )
        if step is None:
            return
        now = datetime.now(UTC)
        if new_status == "queued":
            if step.status == "awaiting_approval":
                step.status = "queued"
                step.lease_owner = None
                step.lease_expires_at = None
                step.next_retry_at = None
                step.updated_at = now
                exe = db.get(WorkflowExecution, step.workflow_execution_id)
                if exe is not None and exe.status == "awaiting_approval":
                    exe.status = "running"
                    exe.updated_at = now
            return
        if new_status in {"rejected", "expired", "invalidated"} and (
            step.status == "awaiting_approval"
        ):
            step.status = "failed"
            step.error_code = f"H_APPROVAL_{new_status.upper()}"
            step.error_summary = reason or f"H-approval request {new_status}."
            step.completed_at = now
            step.updated_at = now
            db.flush()
            WorkflowDAGAdvancer(db).advance(step.workflow_execution_id)

    @staticmethod
    def _audit_denied(
        db: Session,
        ctx: AuthenticatedContext,
        *,
        target_id: str | None,
        reason: str,
    ) -> None:
        audit_service.record_event(
            db,
            event_type="authz.denied",
            outcome="denied",
            visibility_scope="admin_only",
            organization_id=ctx.organization_id,
            store_id=ctx.store_id,
            actor_user_id=ctx.user_id,
            actor_role=ctx.role,
            target_type="h_approval_request",
            target_id=target_id,
            details={"reason": reason},
        )
        db.commit()

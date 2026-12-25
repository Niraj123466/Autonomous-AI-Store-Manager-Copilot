"""Orchestration service for Feature 006 — Autonomous Execution."""

import hmac
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.adapters.exceptions import (
    AutonomousExecutionConflictError,
    AutonomousExecutionForbiddenError,
    AutonomousExecutionNotFoundError,
    AutonomousExecutionValidationError,
    DomainInvariantError,
    DomainNotFoundError,
    DomainValidationError,
    InvalidAutonomousPolicyError,
)
from app.adapters.simulated.erp_adapter import SimulatedERPAdapter
from app.adapters.simulated.task_desk_adapter import SimulatedTaskServiceDeskAdapter
from app.adapters.simulated.wms_adapter import SimulatedWMSAdapter
from app.core.config import Settings, get_settings
from app.core.deps import AuthenticatedContext
from app.models.autonomous_execution import AutonomousExecutionJob
from app.models.employee import Employee
from app.models.erp import PurchaseOrder, Supplier
from app.models.h_approval_request import HApprovalRequest
from app.models.monitoring import MonitoringFinding
from app.models.sku import SKU
from app.models.store import Store
from app.models.task_desk import (
    CustomerComplaint,
    OperationalTask,
    ServiceTicket,
    SimulatedNotification,
)
from app.models.user import User
from app.models.wms import InventoryBalance, StockMovement
from app.observability.propagation import inject_trace_context
from app.repositories.autonomous_execution_repository import AutonomousExecutionRepository
from app.schemas.autonomous_execution import (
    AutonomousExecutionJobOut,
    AutonomousExecutionStateOut,
    ComplaintsPolicy,
    ExecutionScanResponse,
    OverdueTasksPolicy,
    PurchasingPolicy,
    ReplenishmentPolicy,
    TransferPolicy,
    WorkerPolicy,
)
from app.services import audit_service, simulated_clock_service
from app.services.autonomous_policy_service import AutonomousPolicyService
from app.services.autonomous_rule_engine import (
    compute_aut_11_replenishment,
    compute_aut_12_purchase,
    compute_aut_13_transfer,
    compute_aut_22_ticket,
    compute_aut_30_action,
)
from app.services.h_approval_service import HApprovalService

SUPPORTED_ACTIVITIES: tuple[str, ...] = ("AUT-11", "AUT-12", "AUT-13", "AUT-22", "AUT-30")
ACTIVITY_CLASSIFICATIONS: dict[str, str] = {
    "AUT-11": "A",
    "AUT-12": "H",
    "AUT-13": "H",
    "AUT-22": "A",
    "AUT-30": "A",
}


class AutonomousExecutionService:
    """Coordinates deterministic scan, enqueue, execution, verification, and reconciliation."""

    def __init__(
        self,
        *,
        repository: AutonomousExecutionRepository | None = None,
        policy_service: AutonomousPolicyService | None = None,
        h_approval_service: HApprovalService | None = None,
        settings: Settings | None = None,
    ) -> None:
        self._repo = repository or AutonomousExecutionRepository()
        self._policy_service = policy_service or AutonomousPolicyService()
        self._h_approval_service = h_approval_service or HApprovalService()
        self._settings = settings or get_settings()

    # ------------------------------------------------------------------
    # Authorization & Machine-Schedule Auth
    # ------------------------------------------------------------------

    def authorize_store_access(
        self,
        db: Session,
        *,
        ctx: AuthenticatedContext,
        store_id: uuid.UUID,
        action: str = "executions.access",
    ) -> Store:
        """Enforce org/store RBAC for Administrator and Manager callers."""
        store = db.scalar(select(Store).where(Store.id == store_id, Store.is_active.is_(True)))
        if store is None:
            raise AutonomousExecutionNotFoundError("Store not found.")
        if store.organization_id != ctx.organization_id:
            self._audit_denied(
                db,
                organization_id=ctx.organization_id,
                store_id=store_id,
                actor_user_id=ctx.user_id,
                actor_role=ctx.role,
                action=action,
                reason="cross_organization_access",
            )
            raise AutonomousExecutionForbiddenError("Cross-organization execution access denied.")
        if ctx.role == "Manager" and ctx.store_id != store_id:
            self._audit_denied(
                db,
                organization_id=ctx.organization_id,
                store_id=store_id,
                actor_user_id=ctx.user_id,
                actor_role=ctx.role,
                action=action,
                reason="cross_store_access",
            )
            raise AutonomousExecutionForbiddenError("Cross-store execution access denied.")
        if ctx.role not in {"Administrator", "Manager"}:
            raise AutonomousExecutionForbiddenError("Insufficient role for execution access.")
        return store

    def verify_schedule_token(self, presented_token: str | None) -> bool:
        """Constant-time validation against active and previous schedule tokens."""
        if not presented_token:
            return False
        candidates = [
            t
            for t in (
                self._settings.execution_schedule_token,
                self._settings.execution_schedule_previous_token,
            )
            if t
        ]
        if not candidates:
            return False
        matched = False
        for candidate in candidates:
            if hmac.compare_digest(presented_token.encode("utf-8"), candidate.encode("utf-8")):
                matched = True
        return matched

    def check_schedule_allowlists(
        self, *, organization_id: uuid.UUID, store_id: uuid.UUID
    ) -> None:
        raw_orgs = self._settings.execution_schedule_allowed_org_ids.strip()
        if raw_orgs and str(organization_id) not in {
            s.strip() for s in raw_orgs.split(",") if s.strip()
        }:
            raise AutonomousExecutionForbiddenError(
                "Scheduled execution is not allowlisted for this organization."
            )
        raw_stores = self._settings.execution_schedule_allowed_store_ids.strip()
        if raw_stores and str(store_id) not in {
            s.strip() for s in raw_stores.split(",") if s.strip()
        }:
            raise AutonomousExecutionForbiddenError(
                "Scheduled execution is not allowlisted for this store."
            )

    @staticmethod
    def validate_activities(activities: list[str] | None) -> list[str]:
        if activities is None:
            return list(SUPPORTED_ACTIVITIES)
        if not activities:
            raise AutonomousExecutionValidationError(
                "At least one autonomous activity must be specified."
            )
        deduped: list[str] = []
        for act in activities:
            if act not in SUPPORTED_ACTIVITIES:
                raise AutonomousExecutionValidationError(
                    f"Unsupported autonomous activity '{act}'. "
                    f"Only {SUPPORTED_ACTIVITIES} are supported."
                )
            if act not in deduped:
                deduped.append(act)
        return deduped

    # ------------------------------------------------------------------
    # Pause / Resume Controls (DASH-02)
    # ------------------------------------------------------------------

    def get_state_out(
        self,
        db: Session,
        *,
        store: Store,
    ) -> AutonomousExecutionStateOut:
        state = self._repo.ensure_and_lock_state(
            db, organization_id=store.organization_id, store_id=store.id
        )
        rows = db.execute(
            select(AutonomousExecutionJob.status, func.count(AutonomousExecutionJob.id))
            .where(AutonomousExecutionJob.store_id == store.id)
            .group_by(AutonomousExecutionJob.status)
        ).all()
        counts = {str(status): int(cnt) for status, cnt in rows}
        out = AutonomousExecutionStateOut.model_validate(state)
        out.queue_counts = counts
        return out

    def pause_execution(
        self,
        db: Session,
        *,
        store: Store,
        actor_user_id: uuid.UUID,
        actor_role: str,
        reason: str | None = None,
    ) -> AutonomousExecutionStateOut:
        state = self._repo.ensure_and_lock_state(
            db, organization_id=store.organization_id, store_id=store.id
        )
        now = datetime.now(UTC)
        state.status = "paused"
        state.reason = reason
        state.paused_by_user_id = actor_user_id
        state.paused_at = now
        state.updated_at = now
        db.flush()
        audit_service.record_event(
            db,
            event_type="autonomous.execution_paused",
            outcome="success",
            visibility_scope="store_policy_permitted",
            organization_id=store.organization_id,
            store_id=store.id,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            target_type="autonomous_execution_state",
            target_id=str(state.id),
            details={"reason": reason},
        )
        db.commit()
        return self.get_state_out(db, store=store)

    def resume_execution(
        self,
        db: Session,
        *,
        store: Store,
        actor_user_id: uuid.UUID,
        actor_role: str,
        reason: str | None = None,
    ) -> AutonomousExecutionStateOut:
        state = self._repo.ensure_and_lock_state(
            db, organization_id=store.organization_id, store_id=store.id
        )
        now = datetime.now(UTC)
        state.status = "active"
        state.reason = reason
        state.resumed_by_user_id = actor_user_id
        state.resumed_at = now
        state.updated_at = now
        db.flush()
        audit_service.record_event(
            db,
            event_type="autonomous.execution_resumed",
            outcome="success",
            visibility_scope="store_policy_permitted",
            organization_id=store.organization_id,
            store_id=store.id,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            target_type="autonomous_execution_state",
            target_id=str(state.id),
            details={"reason": reason},
        )
        db.commit()
        return self.get_state_out(db, store=store)

    # ------------------------------------------------------------------
    # Scan & Enqueue (Consumes MonitoringFinding + Source Adapters)
    # ------------------------------------------------------------------

    def scan_and_enqueue(
        self,
        db: Session,
        *,
        store: Store,
        trigger_type: str,
        activities: list[str] | None = None,
        idempotency_key: str | None = None,
        actor_user_id: uuid.UUID | None = None,
        actor_role: str | None = None,
        process_inline: bool = False,
        commit: bool = True,
    ) -> ExecutionScanResponse:
        selected = self.validate_activities(activities)
        state = self._repo.ensure_and_lock_state(
            db, organization_id=store.organization_id, store_id=store.id
        )
        if state.status == "paused":
            audit_service.record_event(
                db,
                event_type="autonomous.scan_skipped_paused",
                outcome="success",
                visibility_scope="store_policy_permitted",
                organization_id=store.organization_id,
                store_id=store.id,
                actor_user_id=actor_user_id,
                actor_role=actor_role,
                target_type="autonomous_execution_state",
                target_id=str(state.id),
                details={"trigger_type": trigger_type},
            )
            if commit:
                db.commit()
            return ExecutionScanResponse(
                store_id=store.id,
                status="skipped_paused",
                jobs_enqueued=0,
                jobs_deduplicated=0,
                jobs_processed=0,
                jobs=[],
            )

        sim_now = simulated_clock_service.get_current_time(db, store.id)
        worker_pol = self._safe_worker_policy(db, store)
        created_jobs: list[AutonomousExecutionJob] = []
        dedup_count = 0
        had_partial_failure = False

        # Track SKUs already handled by AUT-13 in this scan for AUT-13-before-AUT-12 precedence
        aut13_active_skus: set[uuid.UUID] = set()

        def _enqueue(job: AutonomousExecutionJob) -> None:
            nonlocal dedup_count
            persisted, created = self._repo.enqueue_job_idempotent(db, job)
            if created:
                created_jobs.append(persisted)
            else:
                dedup_count += 1

        # 1. AUT-11 (Low Shelf Stock)
        if "AUT-11" in selected:
            try:
                rep_pol = self._resolve_typed_policy(
                    db, store, "autonomous.replenishment", ReplenishmentPolicy
                )
                wms = SimulatedWMSAdapter(db)
                balances = wms.list_inventory(store_id=store.id)
                by_sku: dict[uuid.UUID, list[dict[str, Any]]] = {}
                for b in balances:
                    by_sku.setdefault(b["sku_id"], []).append(b)
                shelf_findings = {
                    f.target_entity_id: f
                    for f in db.scalars(
                        select(MonitoringFinding).where(
                            MonitoringFinding.store_id == store.id,
                            MonitoringFinding.activity_id == "MON-05",
                            MonitoringFinding.status.in_(("open", "acknowledged")),
                        )
                    ).all()
                    if f.evidence_json.get("condition") == "shelf_empty_backroom_available"
                }
                for sku_id, sku_bals in by_sku.items():
                    if any(
                        int(b["shelf_quantity"]) <= rep_pol.shelf_min_qty
                        and int(b["backroom_quantity"]) > rep_pol.backroom_min_reserve
                        for b in sku_bals
                    ):
                        active_existing = db.scalar(
                            select(AutonomousExecutionJob).where(
                                AutonomousExecutionJob.store_id == store.id,
                                AutonomousExecutionJob.activity_code == "AUT-11",
                                AutonomousExecutionJob.source_ref_id == str(sku_id),
                                AutonomousExecutionJob.status.in_(
                                    (
                                        "queued",
                                        "evaluating",
                                        "awaiting_task_completion",
                                        "executing",
                                    )
                                ),
                            )
                        )
                        if active_existing is not None:
                            dedup_count += 1
                            continue
                        finding = shelf_findings.get(str(sku_id))
                        idem = (
                            f"aut11:{sku_id}:{idempotency_key}"
                            if idempotency_key
                            else f"aut11:{sku_id}:{sim_now.strftime('%Y%m%d%H')}"
                        )
                        _enqueue(
                            AutonomousExecutionJob(
                                organization_id=store.organization_id,
                                store_id=store.id,
                                activity_code="AUT-11",
                                classification="A",
                                trigger_type="monitoring_finding" if finding else trigger_type,
                                source_ref_type="monitoring_finding" if finding else "sku",
                                source_ref_id=str(sku_id),
                                idempotency_key=idem[:128],
                                status="queued",
                                lifecycle_stage="detection",
                                max_retries=worker_pol.max_retries,
                                payload_json=inject_trace_context(
                                    {
                                        "sku_id": str(sku_id),
                                        "monitoring_finding_id": str(finding.id)
                                        if finding
                                        else None,
                                    }
                                ),
                                triggered_at_sim_time=sim_now,
                            )
                        )
            except InvalidAutonomousPolicyError:
                had_partial_failure = True

        # 2. AUT-13 (Local Shortage - evaluated BEFORE AUT-12)
        if "AUT-13" in selected:
            try:
                tr_pol = self._resolve_typed_policy(
                    db, store, "autonomous.transfer", TransferPolicy
                )
                wms = SimulatedWMSAdapter(db)
                balances = wms.list_inventory(store_id=store.id)
                by_sku_tr: dict[uuid.UUID, list[dict[str, Any]]] = {}
                for b in balances:
                    by_sku_tr.setdefault(b["sku_id"], []).append(b)
                for sku_id, sku_bals in by_sku_tr.items():
                    scope_key = f"sku:{sku_id}"
                    active_shortage = self._repo.has_active_shortage_job(
                        db,
                        organization_id=store.organization_id,
                        store_id=store.id,
                        shortage_scope_key=scope_key,
                    )
                    if active_shortage is not None:
                        aut13_active_skus.add(sku_id)
                        dedup_count += 1
                        continue
                    tr_dec = compute_aut_13_transfer(balances=sku_bals, policy=tr_pol)
                    if tr_dec.eligible:
                        aut13_active_skus.add(sku_id)
                        idem = (
                            f"aut13:{sku_id}:{idempotency_key}"
                            if idempotency_key
                            else f"aut13:{sku_id}:{sim_now.strftime('%Y%m%d%H')}"
                        )
                        _enqueue(
                            AutonomousExecutionJob(
                                organization_id=store.organization_id,
                                store_id=store.id,
                                activity_code="AUT-13",
                                classification="H",
                                trigger_type=trigger_type,
                                source_ref_type="sku",
                                source_ref_id=str(sku_id),
                                shortage_scope_key=scope_key,
                                idempotency_key=idem[:128],
                                status="queued",
                                lifecycle_stage="detection",
                                max_retries=worker_pol.max_retries,
                                payload_json=inject_trace_context({"sku_id": str(sku_id)}),
                                triggered_at_sim_time=sim_now,
                            )
                        )
            except InvalidAutonomousPolicyError:
                had_partial_failure = True

        # 3. AUT-12 (Low Total Stock - only when no active AUT-13 for SKU)
        if "AUT-12" in selected:
            try:
                pur_pol = self._resolve_typed_policy(
                    db, store, "autonomous.purchasing", PurchasingPolicy
                )
                wms = SimulatedWMSAdapter(db)
                balances = wms.list_inventory(store_id=store.id)
                by_sku_pur: dict[uuid.UUID, list[dict[str, Any]]] = {}
                for b in balances:
                    by_sku_pur.setdefault(b["sku_id"], []).append(b)
                skus = list(db.scalars(select(SKU).where(SKU.store_id == store.id)).all())
                for sku in skus:
                    scope_key = f"sku:{sku.id}"
                    if sku.id in aut13_active_skus:
                        continue
                    active_shortage = self._repo.has_active_shortage_job(
                        db,
                        organization_id=store.organization_id,
                        store_id=store.id,
                        shortage_scope_key=scope_key,
                    )
                    if active_shortage is not None:
                        dedup_count += 1
                        continue
                    total_avail = sum(
                        int(b["available_quantity"]) for b in by_sku_pur.get(sku.id, [])
                    )
                    pur_dec = compute_aut_12_purchase(
                        total_available=total_avail,
                        reorder_level=sku.reorder_level,
                        policy=pur_pol,
                        has_active_aut13=False,
                    )
                    if pur_dec.eligible:
                        idem = (
                            f"aut12:{sku.id}:{idempotency_key}"
                            if idempotency_key
                            else f"aut12:{sku.id}:{sim_now.strftime('%Y%m%d%H')}"
                        )
                        _enqueue(
                            AutonomousExecutionJob(
                                organization_id=store.organization_id,
                                store_id=store.id,
                                activity_code="AUT-12",
                                classification="H",
                                trigger_type=trigger_type,
                                source_ref_type="sku",
                                source_ref_id=str(sku.id),
                                shortage_scope_key=scope_key,
                                idempotency_key=idem[:128],
                                status="queued",
                                lifecycle_stage="detection",
                                max_retries=worker_pol.max_retries,
                                payload_json=inject_trace_context({"sku_id": str(sku.id)}),
                                triggered_at_sim_time=sim_now,
                            )
                        )
            except InvalidAutonomousPolicyError:
                had_partial_failure = True

        # 4. AUT-22 (Unprocessed Customer Complaints)
        if "AUT-22" in selected:
            try:
                _ = self._resolve_typed_policy(
                    db, store, "autonomous.complaints", ComplaintsPolicy
                )
                complaints = list(
                    db.scalars(
                        select(CustomerComplaint).where(
                            CustomerComplaint.store_id == store.id,
                            ~select(ServiceTicket.id)
                            .where(
                                ServiceTicket.store_id == store.id,
                                ServiceTicket.complaint_id == CustomerComplaint.id,
                            )
                            .exists(),
                        )
                    ).all()
                )
                for cmp in complaints:
                    _enqueue(
                        AutonomousExecutionJob(
                            organization_id=store.organization_id,
                            store_id=store.id,
                            activity_code="AUT-22",
                            classification="A",
                            trigger_type=trigger_type,
                            source_ref_type="customer_complaint",
                            source_ref_id=str(cmp.id),
                            idempotency_key=f"aut22:complaint:{cmp.id}",
                            status="queued",
                            lifecycle_stage="detection",
                            max_retries=worker_pol.max_retries,
                            payload_json=inject_trace_context({"complaint_id": str(cmp.id)}),
                            triggered_at_sim_time=sim_now,
                        )
                    )
            except InvalidAutonomousPolicyError:
                had_partial_failure = True

        # 5. AUT-30 (Overdue Tasks)
        if "AUT-30" in selected:
            try:
                _ = self._resolve_typed_policy(
                    db, store, "autonomous.overdue_tasks", OverdueTasksPolicy
                )
                overdue_tasks = list(
                    db.scalars(
                        select(OperationalTask).where(
                            OperationalTask.store_id == store.id,
                            OperationalTask.status.in_(("open", "in_progress")),
                            OperationalTask.due_at < sim_now,
                        )
                    ).all()
                )
                for task in overdue_tasks:
                    idem = (
                        f"aut30:{task.id}:{idempotency_key}"
                        if idempotency_key
                        else f"aut30:{task.id}:{sim_now.strftime('%Y%m%d%H%M')}"
                    )
                    _enqueue(
                        AutonomousExecutionJob(
                            organization_id=store.organization_id,
                            store_id=store.id,
                            activity_code="AUT-30",
                            classification="A",
                            trigger_type=trigger_type,
                            source_ref_type="operational_task",
                            source_ref_id=str(task.id),
                            linked_task_id=task.id,
                            idempotency_key=idem[:128],
                            status="queued",
                            lifecycle_stage="detection",
                            max_retries=worker_pol.max_retries,
                            payload_json=inject_trace_context({"task_id": str(task.id)}),
                            triggered_at_sim_time=sim_now,
                        )
                    )
            except InvalidAutonomousPolicyError:
                had_partial_failure = True

        processed = 0
        if process_inline and created_jobs:
            for _j in created_jobs:
                claimed = self._repo.claim_next_job(
                    db,
                    worker_id=f"inline:{actor_user_id or 'system'}",
                    lease_seconds=worker_pol.lease_seconds,
                    now=datetime.now(UTC),
                )
                if claimed is not None:
                    self.process_claimed_job(
                        db,
                        job=claimed,
                        worker_id=str(claimed.lease_owner),
                        actor_user_id=actor_user_id,
                        actor_role=actor_role or "system_worker",
                    )
                    processed += 1

        if commit:
            db.commit()

        return ExecutionScanResponse(
            store_id=store.id,
            status="partial_failure" if had_partial_failure else "completed",
            jobs_enqueued=len(created_jobs),
            jobs_deduplicated=dedup_count,
            jobs_processed=processed,
            jobs=[AutonomousExecutionJobOut.model_validate(j) for j in created_jobs],
        )

    # ------------------------------------------------------------------
    # Claimed Job Execution & Verification (Called by Worker or Inline)
    # ------------------------------------------------------------------

    def process_claimed_job(
        self,
        db: Session,
        *,
        job: AutonomousExecutionJob,
        worker_id: str,
        actor_user_id: uuid.UUID | None = None,
        actor_role: str = "system_worker",
    ) -> AutonomousExecutionJob:
        """Execute and verify a claimed job according to its activity and lifecycle_stage."""
        store = db.scalar(select(Store).where(Store.id == job.store_id))
        if store is None:
            job.status = "failed"
            job.error_code = "STORE_NOT_FOUND"
            job.error_summary = "Store not found."
            return job

        # Pause fence before starting any mutation
        state = self._repo.ensure_and_lock_state(
            db, organization_id=store.organization_id, store_id=store.id
        )
        if state.status == "paused":
            job.status = "queued"
            job.lease_owner = None
            job.lease_expires_at = None
            db.flush()
            return job

        now = datetime.now(UTC)
        sim_now = simulated_clock_service.get_current_time(db, store.id)

        try:
            if job.lifecycle_stage == "verification":
                self._verify_existing_job(db, job=job, store=store, now=now)
                return job

            if job.activity_code == "AUT-11":
                self._execute_aut_11(
                    db, job=job, store=store, sim_now=sim_now, now=now, actor_role=actor_role
                )
            elif job.activity_code == "AUT-13":
                self._execute_aut_13(
                    db, job=job, store=store, sim_now=sim_now, now=now, actor_role=actor_role
                )
            elif job.activity_code == "AUT-12":
                self._execute_aut_12(
                    db, job=job, store=store, sim_now=sim_now, now=now, actor_role=actor_role
                )
            elif job.activity_code == "AUT-22":
                self._execute_aut_22(
                    db, job=job, store=store, sim_now=sim_now, now=now, actor_role=actor_role
                )
            elif job.activity_code == "AUT-30":
                self._execute_aut_30(
                    db, job=job, store=store, sim_now=sim_now, now=now, actor_role=actor_role
                )
        except InvalidAutonomousPolicyError as exc:
            job.status = "blocked"
            job.error_code = exc.code
            job.error_summary = exc.message
        except (DomainValidationError, DomainNotFoundError, DomainInvariantError) as exc:
            job.status = "blocked" if isinstance(exc, DomainInvariantError) else "failed"
            job.error_code = exc.code
            job.error_summary = exc.message
        except Exception as exc:
            job.status = "reconciliation_required"
            job.error_code = type(exc).__name__
            job.error_summary = str(exc)[:300]

        job.lease_owner = None
        job.lease_expires_at = None
        job.updated_at = datetime.now(UTC)
        db.flush()
        return job

    def _execute_aut_11(
        self,
        db: Session,
        *,
        job: AutonomousExecutionJob,
        store: Store,
        sim_now: datetime,
        now: datetime,
        actor_role: str,
    ) -> None:
        if job.lifecycle_stage == "execution":
            # Phase B: awakened by desk.task_completed event
            job.status = "executing"
            db.flush()
            sku_id = uuid.UUID(str(job.payload_json["sku_id"]))
            wh_id = uuid.UUID(str(job.payload_json["warehouse_id"]))
            qty = int(job.payload_json["quantity"])

            existing_mov = db.scalar(
                select(StockMovement).where(
                    StockMovement.store_id == store.id,
                    StockMovement.reference_id == job.idempotency_key,
                )
            )
            if existing_mov is None:
                SimulatedWMSAdapter(db).replenish_shelf(
                    store_id=store.id,
                    warehouse_id=wh_id,
                    sku_id=sku_id,
                    quantity=qty,
                    reason=f"AUT-11 replenishment after task completion ({job.linked_task_id})",
                    reference_id=job.idempotency_key,
                    actor_role=actor_role,
                )
            job.status = "verifying"
            job.lifecycle_stage = "verification"
            db.flush()
            self._verify_existing_job(db, job=job, store=store, now=now)
            return

        # Phase A: compute deterministic quantity, check backroom & employee, create OperationalTask
        pol = self._resolve_typed_policy(
            db, store, "autonomous.replenishment", ReplenishmentPolicy
        )
        sku_id = uuid.UUID(str(job.payload_json["sku_id"]))
        balances = SimulatedWMSAdapter(db).list_inventory(store_id=store.id, sku_id=sku_id)
        emps = [
            {"id": e.id, "is_active": e.is_active}
            for e in db.scalars(
                select(Employee).where(Employee.store_id == store.id, Employee.is_active.is_(True))
            ).all()
        ]
        recent = db.scalar(
            select(func.max(AutonomousExecutionJob.completed_at)).where(
                AutonomousExecutionJob.store_id == store.id,
                AutonomousExecutionJob.activity_code == "AUT-11",
                AutonomousExecutionJob.source_ref_id == str(sku_id),
                AutonomousExecutionJob.status == "completed",
            )
        )
        dec = compute_aut_11_replenishment(
            balances=balances,
            active_employees=emps,
            policy=pol,
            recent_completed_at=recent,
            sim_now=sim_now,
        )
        if not dec.eligible or dec.warehouse_id is None or dec.assigned_employee_id is None:
            job.status = "blocked"
            job.error_code = "AUT_11_NOT_ELIGIBLE"
            job.error_summary = dec.reason
            return

        sku = db.get(SKU, sku_id)
        task_dict = SimulatedTaskServiceDeskAdapter(db).create_task(
            store_id=store.id,
            task_ref=job.idempotency_key,
            title=f"Replenish shelf for {sku.sku_code if sku else sku_id}",
            description=(
                f"Move {dec.quantity} units from backroom to shelf in warehouse {dec.warehouse_id}."
            ),
            priority="high",
            due_at=sim_now + timedelta(hours=pol.task_due_hours),
            assigned_employee_id=dec.assigned_employee_id,
            actor_role=actor_role,
        )
        job.linked_task_id = uuid.UUID(str(task_dict["id"]))
        job.payload_json = {
            **job.payload_json,
            "warehouse_id": str(dec.warehouse_id),
            "quantity": dec.quantity,
            "assigned_employee_id": str(dec.assigned_employee_id),
        }
        job.status = "awaiting_task_completion"
        job.lifecycle_stage = "preparation"
        audit_service.record_event(
            db,
            event_type="autonomous.aut_11.task_assigned",
            outcome="success",
            visibility_scope="store_policy_permitted",
            organization_id=store.organization_id,
            store_id=store.id,
            target_type="autonomous_execution_job",
            target_id=str(job.id),
            details={"task_id": str(job.linked_task_id), "quantity": dec.quantity},
        )

    def _execute_aut_13(
        self,
        db: Session,
        *,
        job: AutonomousExecutionJob,
        store: Store,
        sim_now: datetime,
        now: datetime,
        actor_role: str,
    ) -> None:
        if job.lifecycle_stage == "execution":
            # Approved H-type execution by worker
            assert job.h_approval_request_id is not None
            approval = db.get(HApprovalRequest, job.h_approval_request_id)
            if approval is None or approval.approval_status != "approved":
                job.status = "blocked"
                job.error_code = "H_APPROVAL_REQUIRED"
                job.error_summary = "HApprovalRequest is not formally approved."
                return
            job.status = "executing"
            db.flush()
            from app.services.copilot_tool_executor import CopilotToolExecutor

            evidence = CopilotToolExecutor().execute_approved_h_action(
                db,
                store_id=store.id,
                activity_code="AUT-13",
                target_type=approval.target_type,
                target_id=approval.target_id,
                idempotency_key=approval.idempotency_key,
                actor_user_id=approval.decided_by_user_id or uuid.UUID(int=0),
                actor_role="Manager",
                payload=approval.payload_json,
                organization_id=store.organization_id,
            )
            approval.execution_status = "completed"
            approval.decision_evidence_json = evidence
            approval.executed_at = now
            approval.updated_at = now
            job.status = "completed"
            job.lifecycle_stage = "completion"
            job.verification_evidence_json = evidence
            job.completed_at = now
            return

        pol = self._resolve_typed_policy(db, store, "autonomous.transfer", TransferPolicy)
        sku_id = uuid.UUID(str(job.payload_json["sku_id"]))
        balances = SimulatedWMSAdapter(db).list_inventory(store_id=store.id, sku_id=sku_id)
        dec = compute_aut_13_transfer(balances=balances, policy=pol)
        if not dec.eligible or dec.from_warehouse_id is None or dec.to_warehouse_id is None:
            job.status = "blocked"
            job.error_code = "AUT_13_NOT_ELIGIBLE"
            job.error_summary = dec.reason
            return

        tr = SimulatedWMSAdapter(db).create_transfer_request(
            store_id=store.id,
            transfer_ref=job.idempotency_key,
            from_warehouse_id=dec.from_warehouse_id,
            to_warehouse_id=dec.to_warehouse_id,
            sku_id=sku_id,
            requested_quantity=dec.quantity,
            reason=dec.reason,
            requested_by_user_id=None,
            actor_role=actor_role,
        )
        approval = self._h_approval_service.create_approval_request(
            db,
            organization_id=store.organization_id,
            store_id=store.id,
            activity_code="AUT-13",
            source_channel="autonomous_execution",
            target_type="transfer_request",
            target_id=uuid.UUID(str(tr["id"])),
            requested_by_user_id=None,
            payload={
                "sku_id": str(sku_id),
                "from_warehouse_id": str(dec.from_warehouse_id),
                "to_warehouse_id": str(dec.to_warehouse_id),
                "requested_quantity": dec.quantity,
            },
            idempotency_key=job.idempotency_key,
        )
        job.h_approval_request_id = approval.id
        job.status = "awaiting_h_approval"
        job.lifecycle_stage = "authorization"

    def _execute_aut_12(
        self,
        db: Session,
        *,
        job: AutonomousExecutionJob,
        store: Store,
        sim_now: datetime,
        now: datetime,
        actor_role: str,
    ) -> None:
        if job.lifecycle_stage == "execution":
            assert job.h_approval_request_id is not None
            approval = db.get(HApprovalRequest, job.h_approval_request_id)
            if approval is None or approval.approval_status != "approved":
                job.status = "blocked"
                job.error_code = "H_APPROVAL_REQUIRED"
                job.error_summary = "HApprovalRequest is not formally approved."
                return
            job.status = "executing"
            db.flush()
            from app.services.copilot_tool_executor import CopilotToolExecutor

            evidence = CopilotToolExecutor().execute_approved_h_action(
                db,
                store_id=store.id,
                activity_code="AUT-12",
                target_type=approval.target_type,
                target_id=approval.target_id,
                idempotency_key=approval.idempotency_key,
                actor_user_id=approval.decided_by_user_id or uuid.UUID(int=0),
                actor_role="Manager",
                payload=approval.payload_json,
                organization_id=store.organization_id,
            )
            approval.execution_status = "completed"
            approval.decision_evidence_json = evidence
            approval.executed_at = now
            approval.updated_at = now
            job.status = "completed"
            job.lifecycle_stage = "completion"
            job.verification_evidence_json = evidence
            job.completed_at = now
            return

        pol = self._resolve_typed_policy(db, store, "autonomous.purchasing", PurchasingPolicy)
        sku_id = uuid.UUID(str(job.payload_json["sku_id"]))
        sku = db.scalar(select(SKU).where(SKU.id == sku_id, SKU.store_id == store.id))
        if sku is None:
            job.status = "blocked"
            job.error_code = "SKU_NOT_FOUND"
            job.error_summary = "SKU not found."
            return

        active_aut13 = self._repo.has_active_shortage_job(
            db,
            organization_id=store.organization_id,
            store_id=store.id,
            shortage_scope_key=f"sku:{sku.id}",
            activity_codes=("AUT-13",),
        )
        balances = SimulatedWMSAdapter(db).list_inventory(store_id=store.id, sku_id=sku.id)
        total_avail = sum(int(b["available_quantity"]) for b in balances)
        dec = compute_aut_12_purchase(
            total_available=total_avail,
            reorder_level=sku.reorder_level,
            policy=pol,
            has_active_aut13=active_aut13 is not None,
        )
        if not dec.eligible:
            job.status = "blocked"
            job.error_code = "AUT_12_NOT_ELIGIBLE"
            job.error_summary = dec.reason
            return

        supplier = db.scalar(
            select(Supplier)
            .where(Supplier.store_id == store.id, Supplier.is_active.is_(True))
            .order_by(Supplier.lead_time_days.asc(), Supplier.supplier_code.asc())
        )
        if supplier is None:
            job.status = "blocked"
            job.error_code = "NO_ACTIVE_SUPPLIER"
            job.error_summary = "No active supplier configured for store."
            return

        req = SimulatedERPAdapter(db).create_requisition(
            store_id=store.id,
            requisition_ref=job.idempotency_key,
            sku_id=sku.id,
            supplier_id=supplier.id,
            requested_quantity=dec.quantity,
            reason=dec.reason,
            actor_role=actor_role,
        )
        approval = self._h_approval_service.create_approval_request(
            db,
            organization_id=store.organization_id,
            store_id=store.id,
            activity_code="AUT-12",
            source_channel="autonomous_execution",
            target_type="purchase_requisition",
            target_id=uuid.UUID(str(req["id"])),
            requested_by_user_id=None,
            payload={
                "sku_id": str(sku.id),
                "supplier_id": str(supplier.id),
                "requested_quantity": dec.quantity,
            },
            idempotency_key=job.idempotency_key,
        )
        job.h_approval_request_id = approval.id
        job.status = "awaiting_h_approval"
        job.lifecycle_stage = "authorization"

    def _execute_aut_22(
        self,
        db: Session,
        *,
        job: AutonomousExecutionJob,
        store: Store,
        sim_now: datetime,
        now: datetime,
        actor_role: str,
    ) -> None:
        pol = self._resolve_typed_policy(db, store, "autonomous.complaints", ComplaintsPolicy)
        cmp_id = uuid.UUID(str(job.payload_json["complaint_id"]))
        cmp = db.scalar(
            select(CustomerComplaint).where(
                CustomerComplaint.id == cmp_id, CustomerComplaint.store_id == store.id
            )
        )
        if cmp is None:
            job.status = "failed"
            job.error_code = "COMPLAINT_NOT_FOUND"
            job.error_summary = "CustomerComplaint not found."
            return

        job.status = "executing"
        job.lifecycle_stage = "execution"
        db.flush()

        existing_ticket = db.scalar(
            select(ServiceTicket).where(
                ServiceTicket.store_id == store.id,
                ServiceTicket.complaint_id == cmp.id,
            )
        )
        if existing_ticket is None:
            dec = compute_aut_22_ticket(
                severity=cmp.severity, reported_at=cmp.reported_at, policy=pol
            )
            ticket_dict = SimulatedTaskServiceDeskAdapter(db).create_ticket(
                store_id=store.id,
                ticket_ref=job.idempotency_key,
                title=f"Complaint [{cmp.category}]: {cmp.complaint_ref}",
                priority=dec.priority,
                assigned_queue=dec.assigned_queue,
                sla_due_at=dec.sla_due_at,
                complaint_id=cmp.id,
                actor_role=actor_role,
            )
            job.linked_ticket_id = uuid.UUID(str(ticket_dict["id"]))
        else:
            job.linked_ticket_id = existing_ticket.id

        job.status = "verifying"
        job.lifecycle_stage = "verification"
        db.flush()
        self._verify_existing_job(db, job=job, store=store, now=now)

    def _execute_aut_30(
        self,
        db: Session,
        *,
        job: AutonomousExecutionJob,
        store: Store,
        sim_now: datetime,
        now: datetime,
        actor_role: str,
    ) -> None:
        pol = self._resolve_typed_policy(db, store, "autonomous.overdue_tasks", OverdueTasksPolicy)
        task_id = uuid.UUID(str(job.payload_json["task_id"]))
        task = db.scalar(
            select(OperationalTask).where(
                OperationalTask.id == task_id, OperationalTask.store_id == store.id
            )
        )
        if task is None or task.status not in {"open", "in_progress"}:
            job.status = "blocked"
            job.error_code = "TASK_NOT_ELIGIBLE"
            job.error_summary = "Task missing or already closed."
            return

        has_active_assignee = False
        if task.assigned_employee_id is not None:
            emp = db.scalar(
                select(Employee).where(
                    Employee.store_id == store.id,
                    Employee.id == task.assigned_employee_id,
                    Employee.is_active.is_(True),
                )
            )
            has_active_assignee = emp is not None

        last_rem = db.scalar(
            select(func.max(SimulatedNotification.sent_at_sim_time)).where(
                SimulatedNotification.store_id == store.id,
                SimulatedNotification.task_id == task.id,
                SimulatedNotification.notification_type == "reminder",
            )
        )
        last_esc = db.scalar(
            select(func.max(SimulatedNotification.sent_at_sim_time)).where(
                SimulatedNotification.store_id == store.id,
                SimulatedNotification.task_id == task.id,
                SimulatedNotification.notification_type == "escalation",
            )
        )
        dec = compute_aut_30_action(
            due_at=task.due_at,
            sim_now=sim_now,
            current_escalation_level=task.escalation_level,
            has_active_assignee=has_active_assignee,
            last_reminder_at=last_rem,
            last_escalation_at=last_esc,
            policy=pol,
        )
        if dec.action == "none":
            job.status = "blocked"
            job.error_code = "AUT_30_COOLDOWN_OR_CAP"
            job.error_summary = dec.reason
            return

        job.status = "executing"
        job.lifecycle_stage = "execution"
        db.flush()

        desk = SimulatedTaskServiceDeskAdapter(db)
        if dec.action == "escalation":
            mgr = db.scalar(
                select(User)
                .where(
                    User.organization_id == store.organization_id,
                    User.store_id == store.id,
                    User.role == "Manager",
                    User.is_active.is_(True),
                )
                .order_by(User.created_at.asc())
            )
            if mgr is None:
                mgr = db.scalar(
                    select(User)
                    .where(
                        User.organization_id == store.organization_id,
                        User.role == "Administrator",
                        User.is_active.is_(True),
                    )
                    .order_by(User.created_at.asc())
                )
            if mgr is None:
                job.status = "blocked"
                job.error_code = "NO_ESCALATION_RECIPIENT"
                job.error_summary = "No active Manager or Administrator recipient found."
                return

            desk.update_task(
                store_id=store.id,
                task_id=task.id,
                escalate=True,
                actor_role=actor_role,
            )
            notif = desk.send_notification(
                store_id=store.id,
                task_id=task.id,
                recipient_type="manager",
                recipient_user_id=mgr.id,
                notification_type="escalation",
                escalation_level=dec.new_escalation_level,
                idempotency_key=f"esc:{task.id}:lvl:{dec.new_escalation_level}",
                message=f"Task {task.task_ref} escalated ({dec.reason}).",
                sent_at_sim_time=sim_now,
                actor_role=actor_role,
            )
        else:
            assert task.assigned_employee_id is not None
            notif = desk.send_notification(
                store_id=store.id,
                task_id=task.id,
                recipient_type="employee",
                recipient_employee_id=task.assigned_employee_id,
                notification_type="reminder",
                escalation_level=task.escalation_level,
                idempotency_key=f"rem:{job.idempotency_key}",
                message=f"Reminder: task {task.task_ref} is overdue.",
                sent_at_sim_time=sim_now,
                actor_role=actor_role,
            )

        job.payload_json = {**job.payload_json, "notification_id": str(notif["id"])}
        job.status = "verifying"
        job.lifecycle_stage = "verification"
        db.flush()
        self._verify_existing_job(db, job=job, store=store, now=now)

    def _verify_existing_job(
        self,
        db: Session,
        *,
        job: AutonomousExecutionJob,
        store: Store,
        now: datetime,
    ) -> None:
        """Read-back source-system verification before marking completed."""
        if job.activity_code == "AUT-11":
            mov = db.scalar(
                select(StockMovement).where(
                    StockMovement.store_id == store.id,
                    StockMovement.reference_id == job.idempotency_key,
                )
            )
            if mov is None:
                job.status = "reconciliation_required"
                job.error_code = "VERIFICATION_MISSING_MOVEMENT"
                job.error_summary = "StockMovement not found during read-back verification."
                return
            bal = db.scalar(
                select(InventoryBalance).where(
                    InventoryBalance.store_id == store.id,
                    InventoryBalance.sku_id == mov.sku_id,
                    InventoryBalance.warehouse_id == mov.to_warehouse_id,
                )
            )
            job.verification_evidence_json = {
                "verified": True,
                "movement_id": str(mov.id),
                "shelf_quantity": bal.shelf_quantity if bal else None,
                "backroom_quantity": bal.backroom_quantity if bal else None,
            }
        elif job.activity_code == "AUT-22":
            ticket = db.scalar(
                select(ServiceTicket).where(
                    ServiceTicket.store_id == store.id,
                    ServiceTicket.id == job.linked_ticket_id,
                )
            )
            if ticket is None or ticket.complaint_id is None:
                job.status = "reconciliation_required"
                job.error_code = "VERIFICATION_MISSING_TICKET"
                job.error_summary = "ServiceTicket not found or unlinked."
                return
            job.verification_evidence_json = {
                "verified": True,
                "ticket_id": str(ticket.id),
                "complaint_id": str(ticket.complaint_id),
                "priority": ticket.priority,
            }
        elif job.activity_code == "AUT-30":
            task = db.scalar(
                select(OperationalTask).where(
                    OperationalTask.store_id == store.id,
                    OperationalTask.id == job.linked_task_id,
                )
            )
            notif_id = job.payload_json.get("notification_id")
            notif = (
                db.scalar(
                    select(SimulatedNotification).where(
                        SimulatedNotification.store_id == store.id,
                        SimulatedNotification.id == uuid.UUID(str(notif_id)),
                    )
                )
                if notif_id
                else None
            )
            if task is None or notif is None:
                job.status = "reconciliation_required"
                job.error_code = "VERIFICATION_MISSING_NOTIFICATION"
                job.error_summary = "Task or SimulatedNotification missing during verification."
                return
            job.verification_evidence_json = {
                "verified": True,
                "task_id": str(task.id),
                "escalation_level": task.escalation_level,
                "escalated_at": task.escalated_at.isoformat() if task.escalated_at else None,
                "notification_id": str(notif.id),
            }
        elif job.activity_code in {"AUT-12", "AUT-13"}:
            if job.activity_code == "AUT-12":
                po = db.scalar(
                    select(PurchaseOrder).where(
                        PurchaseOrder.store_id == store.id,
                        PurchaseOrder.po_number == f"PO-{job.idempotency_key[:24]}",
                    )
                )
                if po is None:
                    job.status = "reconciliation_required"
                    job.error_code = "VERIFICATION_MISSING_PO"
                    job.error_summary = "PurchaseOrder not found during verification."
                    return
                job.verification_evidence_json = {"verified": True, "po_id": str(po.id)}
            else:
                mov = db.scalar(
                    select(StockMovement).where(
                        StockMovement.store_id == store.id,
                        StockMovement.reference_id == job.idempotency_key,
                    )
                )
                if mov is None:
                    job.status = "reconciliation_required"
                    job.error_code = "VERIFICATION_MISSING_TRANSFER"
                    job.error_summary = "Transfer StockMovement not found during verification."
                    return
                job.verification_evidence_json = {"verified": True, "movement_id": str(mov.id)}

        job.status = "completed"
        job.lifecycle_stage = "completion"
        job.completed_at = now

    # ------------------------------------------------------------------
    # Manual Reconciliation
    # ------------------------------------------------------------------

    def reconcile_job(
        self,
        db: Session,
        *,
        store: Store,
        job_id: uuid.UUID,
        resolution: str,
        operator_note: str,
        source_reference_id: str | None,
        actor_user_id: uuid.UUID,
        actor_role: str,
    ) -> AutonomousExecutionJob:
        job = self._repo.get_job_by_id(
            db, organization_id=store.organization_id, store_id=store.id, job_id=job_id
        )
        if job is None:
            raise AutonomousExecutionNotFoundError("Autonomous execution job not found.")
        if job.status != "reconciliation_required":
            raise AutonomousExecutionConflictError(
                f"Cannot reconcile job in status '{job.status}'."
            )

        now = datetime.now(UTC)
        if resolution == "mark_failed":
            job.status = "failed"
            job.error_code = "RECONCILED_FAILED"
            job.error_summary = operator_note
            job.updated_at = now
        else:
            if source_reference_id and job.activity_code in {"AUT-11", "AUT-13"}:
                job.idempotency_key = source_reference_id
            self._verify_existing_job(db, job=job, store=store, now=now)
            if job.status != "completed":
                raise AutonomousExecutionConflictError(
                    "Source-system read-back verification failed; cannot mark completed.",
                    code="RECONCILIATION_VERIFICATION_FAILED",
                )
            job.verification_evidence_json = {
                **(job.verification_evidence_json or {}),
                "reconciled_by_user_id": str(actor_user_id),
                "operator_note": operator_note,
            }

        audit_service.record_event(
            db,
            event_type="autonomous.job_reconciled",
            outcome="success",
            visibility_scope="store_policy_permitted",
            organization_id=store.organization_id,
            store_id=store.id,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            target_type="autonomous_execution_job",
            target_id=str(job.id),
            details={"resolution": resolution, "operator_note": operator_note},
        )
        db.commit()
        db.refresh(job)
        return job

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _resolve_typed_policy(
        self, db: Session, store: Store, key: str, expected_cls: type[Any]
    ) -> Any:
        res = self._policy_service.resolve_policy(
            db, organization_id=store.organization_id, store_id=store.id, policy_key=key
        )
        assert isinstance(res.model, expected_cls)
        return res.model

    def _safe_worker_policy(self, db: Session, store: Store) -> WorkerPolicy:
        try:
            res = self._policy_service.resolve_policy(
                db,
                organization_id=store.organization_id,
                store_id=store.id,
                policy_key="autonomous.worker",
            )
            assert isinstance(res.model, WorkerPolicy)
            return res.model
        except InvalidAutonomousPolicyError:
            return WorkerPolicy(
                lease_seconds=self._settings.execution_worker_lease_seconds,
                max_retries=self._settings.execution_worker_max_retries,
                backoff_base_seconds=self._settings.execution_worker_backoff_base_seconds,
            )

    @staticmethod
    def _audit_denied(
        db: Session,
        *,
        organization_id: uuid.UUID,
        store_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        actor_role: str,
        action: str,
        reason: str,
    ) -> None:
        audit_service.record_event(
            db,
            event_type="authz.denied",
            outcome="denied",
            visibility_scope="admin_only",
            organization_id=organization_id,
            store_id=store_id,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            target_type="autonomous_execution",
            target_id=str(store_id),
            details={"action": action, "reason": reason},
        )
        db.commit()

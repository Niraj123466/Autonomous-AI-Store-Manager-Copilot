"""Orchestration service for Proactive Monitoring runs, findings, pause/resume, and scheduling."""

import hmac
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.exceptions import (
    InvalidMonitoringPolicyError,
    MonitoringConflictError,
    MonitoringForbiddenError,
    MonitoringNotFoundError,
    MonitoringValidationError,
)
from app.core.config import Settings, get_settings
from app.core.deps import AuthenticatedContext
from app.db import security_context
from app.models.monitoring import MonitoringFinding, MonitoringRun, MonitoringState
from app.models.store import Store
from app.repositories.monitoring_repository import MonitoringRepository
from app.schemas.monitoring import (
    MonitoringPolicyEntryOut,
    MonitoringPolicyKey,
    PrioritizationPolicy,
    PrioritizedIssuesResponse,
    SalesShortfallPolicy,
    ShiftCoveragePolicy,
    StockLevelsPolicy,
    SupplyRiskPolicy,
)
from app.services import audit_service, simulated_clock_service
from app.services.monitoring_evaluators import (
    ActivityEvaluationResult,
    evaluate_mon_01,
    evaluate_mon_05,
    evaluate_mon_07,
    evaluate_mon_09,
)
from app.services.monitoring_policy_service import MonitoringPolicyService
from app.services.monitoring_prioritization import rank_unresolved_issues

SUPPORTED_EVAL_ACTIVITIES: tuple[str, ...] = ("MON-01", "MON-05", "MON-07", "MON-09")

_FINDING_TRANSITIONS: dict[str, set[str]] = {
    "open": {"acknowledged", "dismissed", "resolved"},
    "acknowledged": {"dismissed", "resolved"},
    "resolved": set(),
    "dismissed": set(),
}


class MonitoringService:
    """Coordinates deterministic monitoring runs, lifecycle transitions, and access control."""

    def __init__(
        self,
        *,
        repository: MonitoringRepository | None = None,
        policy_service: MonitoringPolicyService | None = None,
        settings: Settings | None = None,
    ) -> None:
        self._repo = repository or MonitoringRepository()
        self._policy_service = policy_service or MonitoringPolicyService()
        self._settings = settings or get_settings()

    # ------------------------------------------------------------------
    # Authorization & Scope Helpers
    # ------------------------------------------------------------------

    def authorize_store_access(
        self,
        db: Session,
        *,
        ctx: AuthenticatedContext,
        store_id: uuid.UUID,
        action: str = "monitoring.access",
    ) -> Store:
        """Enforce org/store RBAC for Manager and Administrator callers."""
        store = db.scalar(select(Store).where(Store.id == store_id, Store.is_active.is_(True)))
        if store is None:
            raise MonitoringNotFoundError("Store not found.")

        if store.organization_id != ctx.organization_id:
            self._audit_denied(
                db,
                organization_id=ctx.organization_id,
                store_id=store_id,
                actor_user_id=ctx.user.id,
                actor_role=ctx.user.role,
                action=action,
                reason="cross_organization_access",
            )
            raise MonitoringForbiddenError("Cross-organization monitoring access denied.")

        if ctx.user.role == "Manager" and ctx.user.store_id != store_id:
            self._audit_denied(
                db,
                organization_id=ctx.organization_id,
                store_id=store_id,
                actor_user_id=ctx.user.id,
                actor_role=ctx.user.role,
                action=action,
                reason="cross_store_access",
            )
            raise MonitoringForbiddenError("Cross-store monitoring access denied.")

        if ctx.user.role not in {"Administrator", "Manager"}:
            self._audit_denied(
                db,
                organization_id=ctx.organization_id,
                store_id=store_id,
                actor_user_id=ctx.user.id,
                actor_role=ctx.user.role,
                action=action,
                reason="insufficient_role",
            )
            raise MonitoringForbiddenError("Insufficient role for monitoring access.")

        return store

    def verify_schedule_token(self, presented_token: str | None) -> bool:
        """Constant-time validation against current and previous schedule tokens."""
        if not presented_token:
            return False
        candidates = [
            t
            for t in (
                self._settings.monitoring_schedule_token,
                self._settings.monitoring_schedule_previous_token,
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

    def _check_schedule_allowlists(
        self,
        *,
        organization_id: uuid.UUID,
        store_id: uuid.UUID,
    ) -> None:
        raw_orgs = self._settings.monitoring_schedule_allowed_org_ids.strip()
        if raw_orgs:
            allowed_orgs = {item.strip() for item in raw_orgs.split(",") if item.strip()}
            if str(organization_id) not in allowed_orgs:
                raise MonitoringForbiddenError(
                    "Scheduled trigger is not allowlisted for this organization."
                )

        raw_stores = self._settings.monitoring_schedule_allowed_store_ids.strip()
        if raw_stores:
            allowed_stores = {item.strip() for item in raw_stores.split(",") if item.strip()}
            if str(store_id) not in allowed_stores:
                raise MonitoringForbiddenError(
                    "Scheduled trigger is not allowlisted for this store."
                )

    def _validate_activities(self, activities: list[str] | None) -> list[str]:
        if activities is None:
            return list(SUPPORTED_EVAL_ACTIVITIES)
        if not activities:
            raise MonitoringValidationError("At least one monitoring activity must be specified.")
        deduped: list[str] = []
        for act in activities:
            if act not in SUPPORTED_EVAL_ACTIVITIES:
                raise MonitoringValidationError(
                    f"Unsupported monitoring activity '{act}'. "
                    f"Only {SUPPORTED_EVAL_ACTIVITIES} are supported."
                )
            if act not in deduped:
                deduped.append(act)
        return deduped

    # ------------------------------------------------------------------
    # Evaluation Execution (Single Transaction Boundary)
    # ------------------------------------------------------------------

    def run_evaluation(
        self,
        db: Session,
        *,
        store: Store,
        trigger_type: str,
        triggered_by_user_id: uuid.UUID | None = None,
        actor_role: str | None = None,
        activities: list[str] | None = None,
        idempotency_key: str | None = None,
        evaluated_at_sim_time: datetime | None = None,
        is_out_of_order_replay: bool = False,
        commit: bool = True,
    ) -> MonitoringRun:
        """Execute a deterministic monitoring evaluation under a per-store FOR UPDATE lock."""
        selected = self._validate_activities(activities)

        try:
            # Acquire per-store FOR UPDATE row lock (held across entire persistence transaction)
            state = self._repo.ensure_and_lock_state(
                db,
                organization_id=store.organization_id,
                store_id=store.id,
            )

            if idempotency_key is not None:
                existing_run = self._repo.get_run_by_idempotency_key(
                    db, store_id=store.id, idempotency_key=idempotency_key
                )
                if existing_run is not None:
                    if commit:
                        db.commit()
                    return existing_run

            sim_now = evaluated_at_sim_time or simulated_clock_service.get_current_time(
                db, store.id
            )
            if sim_now.tzinfo is None:
                sim_now = sim_now.replace(tzinfo=UTC)

            if state.status == "paused" and trigger_type in {"scheduled", "event_replay"}:
                run = self._repo.create_run(
                    db,
                    organization_id=store.organization_id,
                    store_id=store.id,
                    trigger_type=trigger_type,
                    idempotency_key=idempotency_key,
                    triggered_by_user_id=triggered_by_user_id,
                    evaluated_at_sim_time=sim_now,
                    status="skipped_paused",
                )
                self._repo.finalize_run(
                    db,
                    run,
                    status="skipped_paused",
                    activity_results_json={
                        act: {"status": "skipped_paused", "detected": 0, "resolved": 0}
                        for act in selected
                    },
                    findings_created=0,
                    findings_updated=0,
                    findings_resolved=0,
                )
                audit_service.record_event(
                    db,
                    event_type="monitoring.run_skipped_paused",
                    outcome="success",
                    visibility_scope="store_policy_permitted",
                    organization_id=store.organization_id,
                    store_id=store.id,
                    actor_user_id=triggered_by_user_id,
                    actor_role=actor_role,
                    target_type="monitoring_run",
                    target_id=str(run.id),
                    details={"trigger_type": trigger_type},
                )
                if commit:
                    db.commit()
                return run

            run = self._repo.create_run(
                db,
                organization_id=store.organization_id,
                store_id=store.id,
                trigger_type=trigger_type,
                idempotency_key=idempotency_key,
                triggered_by_user_id=triggered_by_user_id,
                evaluated_at_sim_time=sim_now,
                status="running",
            )

            activity_results: dict[str, Any] = {}
            total_created = 0
            total_updated = 0
            total_resolved = 0
            completed_count = 0
            blocked_count = 0
            failed_count = 0
            errors: list[str] = []

            for act in selected:
                res = self._evaluate_single_activity(
                    db,
                    store=store,
                    activity_id=act,
                    sim_now=sim_now,
                )
                act_created = 0
                act_updated = 0
                act_resolved = 0

                if res.status == "completed":
                    completed_count += 1
                    for det in res.detections:
                        finding, action = self._repo.upsert_active_finding(
                            db,
                            organization_id=store.organization_id,
                            store_id=store.id,
                            run=run,
                            item=det,
                            is_out_of_order_replay=is_out_of_order_replay,
                        )
                        if action == "created":
                            act_created += 1
                            try:
                                from app.services.workflow_event_dispatcher import (
                                    WorkflowEventDispatcher,
                                )

                                with db.begin_nested():
                                    WorkflowEventDispatcher(db).dispatch_event(
                                        organization_id=store.organization_id,
                                        store_id=store.id,
                                        event_type="monitoring.finding.created",
                                        source_event_id=str(finding.id),
                                        payload={
                                            "finding_id": str(finding.id),
                                            "activity_id": act,
                                            "severity": finding.severity,
                                            "dedup_key": finding.dedup_key,
                                            "title": finding.title,
                                        },
                                        occurred_at=sim_now,
                                    )
                            except Exception:
                                pass
                        elif action == "updated":
                            act_updated += 1

                    resolved_list = self._repo.auto_resolve_cleared_findings(
                        db,
                        store_id=store.id,
                        activity_id=act,
                        active_dedup_keys=res.active_dedup_keys,
                        run=run,
                        is_out_of_order_replay=is_out_of_order_replay,
                    )
                    act_resolved = len(resolved_list)
                elif res.status == "blocked":
                    blocked_count += 1
                    if res.error:
                        errors.append(f"{act}: {res.error}")
                else:
                    failed_count += 1
                    if res.error:
                        errors.append(f"{act}: {res.error}")

                total_created += act_created
                total_updated += act_updated
                total_resolved += act_resolved
                activity_results[act] = {
                    "status": res.status,
                    "detected": len(res.detections),
                    "created": act_created,
                    "updated": act_updated,
                    "resolved": act_resolved,
                    "error": res.error,
                }

            if failed_count == len(selected):
                final_status = "failed"
            elif blocked_count == len(selected):
                final_status = "blocked"
            elif failed_count > 0 or blocked_count > 0:
                final_status = "partial_failure"
            else:
                final_status = "completed"

            self._repo.finalize_run(
                db,
                run,
                status=final_status,
                activity_results_json=activity_results,
                findings_created=total_created,
                findings_updated=total_updated,
                findings_resolved=total_resolved,
                error_summary="; ".join(errors) if errors else None,
            )

            audit_service.record_event(
                db,
                event_type="monitoring.run_executed",
                outcome="success" if final_status == "completed" else "failure",
                visibility_scope="store_policy_permitted",
                organization_id=store.organization_id,
                store_id=store.id,
                actor_user_id=triggered_by_user_id,
                actor_role=actor_role,
                target_type="monitoring_run",
                target_id=str(run.id),
                details={
                    "trigger_type": trigger_type,
                    "status": final_status,
                    "findings_created": total_created,
                    "findings_updated": total_updated,
                    "findings_resolved": total_resolved,
                },
            )
            if commit:
                db.commit()
            return run
        except Exception:
            if commit:
                db.rollback()
            raise

    def _evaluate_single_activity(
        self,
        db: Session,
        *,
        store: Store,
        activity_id: str,
        sim_now: datetime,
    ) -> ActivityEvaluationResult:
        """Evaluate one monitoring activity with fault & invalid-policy isolation."""
        try:
            if activity_id == "MON-01":
                pol = self._policy_service.resolve_policy(
                    db,
                    organization_id=store.organization_id,
                    store_id=store.id,
                    policy_key="monitoring.sales_shortfall",
                ).model
                assert isinstance(pol, SalesShortfallPolicy)
                return evaluate_mon_01(db, store=store, sim_now=sim_now, policy=pol)

            if activity_id == "MON-05":
                pol = self._policy_service.resolve_policy(
                    db,
                    organization_id=store.organization_id,
                    store_id=store.id,
                    policy_key="monitoring.stock_levels",
                ).model
                assert isinstance(pol, StockLevelsPolicy)
                return evaluate_mon_05(db, store=store, policy=pol)

            if activity_id == "MON-07":
                pol = self._policy_service.resolve_policy(
                    db,
                    organization_id=store.organization_id,
                    store_id=store.id,
                    policy_key="monitoring.supply_risk",
                ).model
                assert isinstance(pol, SupplyRiskPolicy)
                return evaluate_mon_07(db, store=store, sim_now=sim_now, policy=pol)

            if activity_id == "MON-09":
                pol = self._policy_service.resolve_policy(
                    db,
                    organization_id=store.organization_id,
                    store_id=store.id,
                    policy_key="monitoring.shift_coverage",
                ).model
                assert isinstance(pol, ShiftCoveragePolicy)
                return evaluate_mon_09(db, store=store, sim_now=sim_now, policy=pol)

            return ActivityEvaluationResult(
                activity_id=activity_id, status="failed", error="unsupported_activity"
            )
        except InvalidMonitoringPolicyError as exc:
            return ActivityEvaluationResult(
                activity_id=activity_id,
                status="blocked",
                error=f"invalid_policy_configuration:{exc.message}",
            )
        except Exception as exc:
            return ActivityEvaluationResult(
                activity_id=activity_id,
                status="failed",
                error=f"evaluation_error:{type(exc).__name__}",
            )

    # ------------------------------------------------------------------
    # Scheduled Trigger (External CronJob / K8s CronJob)
    # ------------------------------------------------------------------

    def trigger_scheduled_run(
        self,
        db: Session,
        *,
        organization_id: uuid.UUID,
        store_id: uuid.UUID,
        idempotency_key: str,
        activities: list[str] | None,
        ctx: AuthenticatedContext | None = None,
        schedule_token: str | None = None,
    ) -> MonitoringRun:
        """Authenticate and execute a scheduled run via machine token or Admin JWT."""
        actor_user_id: uuid.UUID | None = None
        actor_role: str

        if ctx is not None:
            if ctx.user.role != "Administrator":
                self._audit_denied(
                    db,
                    organization_id=ctx.organization_id,
                    store_id=store_id,
                    actor_user_id=ctx.user.id,
                    actor_role=ctx.user.role,
                    action="monitoring.scheduled_run",
                    reason="manager_forbidden_on_scheduled_endpoint",
                )
                raise MonitoringForbiddenError(
                    "Only Administrators or scheduled service tokens may invoke scheduled runs."
                )
            if ctx.organization_id != organization_id:
                self._audit_denied(
                    db,
                    organization_id=ctx.organization_id,
                    store_id=store_id,
                    actor_user_id=ctx.user.id,
                    actor_role=ctx.user.role,
                    action="monitoring.scheduled_run",
                    reason="cross_organization_scheduled_run",
                )
                raise MonitoringForbiddenError("Cross-organization scheduled run denied.")
            actor_user_id = ctx.user.id
            actor_role = ctx.user.role
        else:
            if not self.verify_schedule_token(schedule_token):
                security_context.record_preauth_security_event(
                    db,
                    event_type="auth.scheduled_token_denied",
                    outcome="denied",
                    target_id="monitoring.scheduled_run",
                    reason="invalid_schedule_token",
                )
                db.commit()
                raise MonitoringForbiddenError("Invalid or missing monitoring schedule token.")
            self._check_schedule_allowlists(organization_id=organization_id, store_id=store_id)
            security_context.set_security_context(
                db,
                organization_id=organization_id,
                store_id=store_id,
                actor_role="system_scheduler",
                scope_mode="store",
            )
            actor_role = "system_scheduler"

        store = db.scalar(
            select(Store).where(
                Store.id == store_id,
                Store.organization_id == organization_id,
                Store.is_active.is_(True),
            )
        )
        if store is None:
            raise MonitoringNotFoundError("Store not found in specified organization.")

        return self.run_evaluation(
            db,
            store=store,
            trigger_type="scheduled",
            triggered_by_user_id=actor_user_id,
            actor_role=actor_role,
            activities=activities,
            idempotency_key=idempotency_key,
            commit=True,
        )

    # ------------------------------------------------------------------
    # State, Pause/Resume, Findings Lifecycle, Priorities & Policies
    # ------------------------------------------------------------------

    def get_state_with_latest_run(
        self, db: Session, *, store: Store
    ) -> tuple[MonitoringState, MonitoringRun | None]:
        state = self._repo.ensure_and_lock_state(
            db, organization_id=store.organization_id, store_id=store.id
        )
        latest = self._repo.get_latest_run(db, store_id=store.id)
        db.commit()
        return state, latest

    def pause_monitoring(
        self,
        db: Session,
        *,
        store: Store,
        ctx: AuthenticatedContext,
        reason: str | None = None,
    ) -> MonitoringState:
        state = self._repo.ensure_and_lock_state(
            db, organization_id=store.organization_id, store_id=store.id
        )
        now = datetime.now(UTC)
        state.status = "paused"
        state.reason = reason
        state.paused_by_user_id = ctx.user.id
        state.paused_at = now
        db.flush()
        audit_service.record_event(
            db,
            event_type="monitoring.paused",
            outcome="success",
            visibility_scope="store_policy_permitted",
            organization_id=store.organization_id,
            store_id=store.id,
            actor_user_id=ctx.user.id,
            actor_role=ctx.user.role,
            target_type="monitoring_state",
            target_id=str(state.id),
            details={"reason": reason},
        )
        db.commit()
        return state

    def resume_monitoring(
        self,
        db: Session,
        *,
        store: Store,
        ctx: AuthenticatedContext,
        reason: str | None = None,
    ) -> MonitoringState:
        state = self._repo.ensure_and_lock_state(
            db, organization_id=store.organization_id, store_id=store.id
        )
        now = datetime.now(UTC)
        state.status = "active"
        state.reason = reason
        state.resumed_by_user_id = ctx.user.id
        state.resumed_at = now
        db.flush()
        audit_service.record_event(
            db,
            event_type="monitoring.resumed",
            outcome="success",
            visibility_scope="store_policy_permitted",
            organization_id=store.organization_id,
            store_id=store.id,
            actor_user_id=ctx.user.id,
            actor_role=ctx.user.role,
            target_type="monitoring_state",
            target_id=str(state.id),
            details={"reason": reason},
        )
        db.commit()
        return state

    def list_runs(
        self, db: Session, *, store: Store, limit: int = 50, offset: int = 0
    ) -> list[MonitoringRun]:
        return self._repo.list_runs(db, store_id=store.id, limit=limit, offset=offset)

    def list_findings(
        self,
        db: Session,
        *,
        store: Store,
        status: str | None = None,
        activity_id: str | None = None,
        severity: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[MonitoringFinding]:
        return self._repo.list_findings(
            db,
            store_id=store.id,
            status=status,
            activity_id=activity_id,
            severity=severity,
            limit=limit,
            offset=offset,
        )

    def get_finding(
        self, db: Session, *, store: Store, finding_id: uuid.UUID
    ) -> MonitoringFinding:
        finding = self._repo.get_finding(db, store_id=store.id, finding_id=finding_id)
        if finding is None:
            raise MonitoringNotFoundError("Monitoring finding not found.")
        return finding

    def transition_finding(
        self,
        db: Session,
        *,
        store: Store,
        finding_id: uuid.UUID,
        target_status: str,
        ctx: AuthenticatedContext,
        note: str | None = None,
    ) -> MonitoringFinding:
        self._repo.ensure_and_lock_state(
            db, organization_id=store.organization_id, store_id=store.id
        )
        finding = self._repo.get_finding(db, store_id=store.id, finding_id=finding_id)
        if finding is None:
            raise MonitoringNotFoundError("Monitoring finding not found.")

        allowed = _FINDING_TRANSITIONS.get(finding.status, set())
        if target_status not in allowed:
            raise MonitoringConflictError(
                f"Cannot transition finding from '{finding.status}' to '{target_status}'."
            )

        now = datetime.now(UTC)
        finding.status = target_status
        if target_status == "acknowledged":
            finding.acknowledged_by_user_id = ctx.user.id
            finding.acknowledged_at = now
            finding.acknowledgement_note = note
        elif target_status == "dismissed":
            finding.dismissed_by_user_id = ctx.user.id
            finding.dismissed_at = now
            finding.dismissal_note = note
        elif target_status == "resolved":
            finding.resolved_at = now
            finding.resolution_evidence_json = {
                "auto_resolved": False,
                "resolved_by_user_id": str(ctx.user.id),
                "note": note,
            }

        db.flush()
        audit_service.record_event(
            db,
            event_type=f"monitoring.finding_{target_status}",
            outcome="success",
            visibility_scope="store_policy_permitted",
            organization_id=store.organization_id,
            store_id=store.id,
            actor_user_id=ctx.user.id,
            actor_role=ctx.user.role,
            target_type="monitoring_finding",
            target_id=str(finding.id),
            details={"activity_id": finding.activity_id, "note": note},
        )
        db.commit()
        return finding

    def get_prioritized_issues(
        self,
        db: Session,
        *,
        store: Store,
        include_tasks: bool = True,
        limit: int = 50,
    ) -> PrioritizedIssuesResponse:
        pol = self._policy_service.resolve_policy(
            db,
            organization_id=store.organization_id,
            store_id=store.id,
            policy_key="monitoring.prioritization",
        ).model
        assert isinstance(pol, PrioritizationPolicy)
        sim_now = simulated_clock_service.get_current_time(db, store.id)
        if sim_now.tzinfo is None:
            sim_now = sim_now.replace(tzinfo=UTC)
        return rank_unresolved_issues(
            db,
            store_id=store.id,
            sim_now=sim_now,
            policy=pol,
            repository=self._repo,
            include_tasks=include_tasks,
            limit=limit,
        )

    def list_policies(self, db: Session, *, store: Store) -> list[MonitoringPolicyEntryOut]:
        return self._policy_service.list_effective_policies(
            db, organization_id=store.organization_id, store_id=store.id
        )

    def update_policy(
        self,
        db: Session,
        *,
        store: Store,
        ctx: AuthenticatedContext,
        policy_key: MonitoringPolicyKey,
        value: dict[str, Any],
    ) -> MonitoringPolicyEntryOut:
        if ctx.user.role != "Administrator":
            self._audit_denied(
                db,
                organization_id=ctx.organization_id,
                store_id=store.id,
                actor_user_id=ctx.user.id,
                actor_role=ctx.user.role,
                action="monitoring.policy_update",
                reason="admin_required",
            )
            raise MonitoringForbiddenError("Only Administrators may update monitoring policies.")

        entry = self._policy_service.upsert_store_policy(
            db,
            organization_id=store.organization_id,
            store_id=store.id,
            policy_key=policy_key,
            raw_value=value,
            updated_by_user_id=ctx.user.id,
        )
        audit_service.record_event(
            db,
            event_type="monitoring.policy_updated",
            outcome="success",
            visibility_scope="admin_only",
            organization_id=store.organization_id,
            store_id=store.id,
            actor_user_id=ctx.user.id,
            actor_role=ctx.user.role,
            target_type="policy_record",
            target_id=policy_key,
            details={"policy_key": policy_key},
        )
        db.commit()
        return entry

    def _audit_denied(
        self,
        db: Session,
        *,
        organization_id: uuid.UUID,
        store_id: uuid.UUID,
        actor_user_id: uuid.UUID | None,
        actor_role: str | None,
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
            target_type="monitoring",
            target_id=str(store_id),
            details={"action": action, "reason": reason},
        )
        db.commit()

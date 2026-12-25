"""PostgreSQL-backed WorkflowSchedulerTick service (Phase 3 C.4)."""

import uuid
from datetime import UTC, datetime, timedelta

from opentelemetry import context as otel_context
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import security_context
from app.models.store import Store
from app.models.workflow import WorkflowTrigger
from app.observability.telemetry import get_tracer
from app.services import audit_service, simulated_clock_service
from app.services.workflow_cron import next_cron_fire_time
from app.services.workflow_service import (
    WorkflowConflictError,
    WorkflowService,
    WorkflowValidationAPIError,
)
from app.services.workflow_trigger_service import WorkflowTriggerService


class WorkflowSchedulerService:
    """Claims due scheduled triggers with SKIP LOCKED and fires pinned workflow executions."""

    def run_tick(
        self,
        db: Session,
        *,
        now: datetime | None = None,
        limit: int = 20,
    ) -> int:
        """Claim due scheduled triggers atomically and instantiate executions per store."""
        ts = now or datetime.now(UTC)
        claimed = security_context.scheduler_claim_due_triggers(
            db, now=ts, limit=limit, claim_lease_seconds=60
        )
        db.commit()

        fired_count = 0
        for trig in claimed:
            store_ids: list[uuid.UUID]
            if trig.store_id is not None:
                store_ids = [trig.store_id]
            else:
                security_context.set_security_context(
                    db,
                    organization_id=trig.organization_id,
                    store_id=None,
                    actor_role="system_sync",
                    scope_mode="org_wide",
                )
                store_ids = list(
                    db.scalars(
                        select(Store.id).where(
                            Store.organization_id == trig.organization_id,
                            Store.is_active.is_(True),
                        )
                    ).all()
                )
                db.commit()

            for sid in store_ids:
                tracer = get_tracer("app.workflow.scheduler")
                with tracer.start_as_current_span(
                    "workflow.trigger.scheduled",
                    context=otel_context.Context(),
                    attributes={
                        "asm.trigger.id": str(trig.trigger_id),
                        "asm.trigger.type": "schedule",
                        "asm.trigger.clock_mode": trig.schedule_clock_mode,
                    },
                ) as span:
                    fired = self._process_store_trigger(db, trig=trig, store_id=sid, wall_now=ts)
                    span.set_attribute("asm.trigger.fired", fired)
                    if fired:
                        fired_count += 1
        return fired_count

    def _process_store_trigger(
        self,
        db: Session,
        *,
        trig: security_context.ClaimedScheduledTrigger,
        store_id: uuid.UUID,
        wall_now: datetime,
    ) -> bool:
        try:
            security_context.set_security_context(
                db,
                organization_id=trig.organization_id,
                store_id=store_id,
                actor_role="system_scheduler",
                scope_mode="store",
            )
            store = db.get(Store, store_id)
            tz_name = store.timezone if store is not None else "UTC"
            eval_now = (
                simulated_clock_service.get_current_time(db, store_id)
                if trig.schedule_clock_mode == "simulated"
                else wall_now
            )

            # Check if actually due for this store's clock
            if (
                trig.previous_next_fire_at is not None
                and eval_now < trig.previous_next_fire_at
            ):
                trig_row = db.get(WorkflowTrigger, trig.trigger_id)
                if trig_row is not None:
                    trig_row.next_fire_at = trig.previous_next_fire_at
                    trig_row.updated_at = wall_now
                db.commit()
                return False

            # Check cooldown
            in_cooldown = (
                trig.last_fired_at is not None
                and trig.cooldown_seconds > 0
                and (eval_now - trig.last_fired_at) < timedelta(seconds=trig.cooldown_seconds)
            )
            next_fire = next_cron_fire_time(trig.schedule_cron, after=eval_now, tz_name=tz_name)

            if in_cooldown:
                trig_row = db.get(WorkflowTrigger, trig.trigger_id)
                if trig_row is not None:
                    trig_row.next_fire_at = next_fire
                    trig_row.updated_at = wall_now
                db.commit()
                return False

            wf_svc = WorkflowService(db)
            trig_svc = WorkflowTriggerService(db)
            pinned_wf = trig_svc.resolve_pinned_workflow(
                organization_id=trig.organization_id,
                activity_definition_id=trig.activity_definition_id,
                workflow_definition_id=trig.workflow_definition_id,
            )

            slot_dt = trig.previous_next_fire_at or eval_now.replace(second=0, microsecond=0)
            idem_key = f"sched:{trig.trigger_id}:{store_id}:{slot_dt.isoformat()}"

            exe, deduplicated = wf_svc.instantiate_execution(
                workflow_definition=pinned_wf,
                organization_id=trig.organization_id,
                store_id=store_id,
                trigger_type="schedule",
                idempotency_key=idem_key,
                input_context=trig.default_input_json,
                workflow_trigger_id=trig.trigger_id,
                activity_definition_id=trig.activity_definition_id,
                triggered_by_user_id=None,
            )

            trig_row = db.get(WorkflowTrigger, trig.trigger_id)
            if trig_row is not None:
                trig_row.last_fired_at = eval_now
                trig_row.next_fire_at = next_fire
                trig_row.updated_at = wall_now

            if not deduplicated:
                audit_service.record_event(
                    db,
                    event_type="workflow.scheduler.fired",
                    outcome="success",
                    visibility_scope="store_policy_permitted",
                    organization_id=trig.organization_id,
                    store_id=store_id,
                    actor_user_id=None,
                    actor_role="system_scheduler",
                    target_type="workflow_execution",
                    target_id=str(exe.id),
                    details={"trigger_id": str(trig.trigger_id), "slot": slot_dt.isoformat()},
                )
            db.commit()
            return not deduplicated
        except (WorkflowConflictError, WorkflowValidationAPIError) as exc:
            db.rollback()
            self._record_scheduler_failure(
                db, trig=trig, store_id=store_id, wall_now=wall_now, err=str(exc)
            )
            return False
        except Exception:
            db.rollback()
            raise

    @staticmethod
    def _record_scheduler_failure(
        db: Session,
        *,
        trig: security_context.ClaimedScheduledTrigger,
        store_id: uuid.UUID,
        wall_now: datetime,
        err: str,
    ) -> None:
        security_context.set_security_context(
            db,
            organization_id=trig.organization_id,
            store_id=store_id,
            actor_role="system_scheduler",
            scope_mode="store",
        )
        store = db.get(Store, store_id)
        tz_name = store.timezone if store is not None else "UTC"
        trig_row = db.get(WorkflowTrigger, trig.trigger_id)
        if trig_row is not None:
            trig_row.next_fire_at = next_cron_fire_time(
                trig.schedule_cron, after=wall_now, tz_name=tz_name
            )
            trig_row.updated_at = wall_now
        audit_service.record_event(
            db,
            event_type="workflow.scheduler.trigger_failed",
            outcome="failure",
            visibility_scope="admin_only",
            organization_id=trig.organization_id,
            store_id=store_id,
            actor_user_id=None,
            actor_role="system_scheduler",
            target_type="workflow_trigger",
            target_id=str(trig.trigger_id),
            details={"error": err[:300]},
        )
        db.commit()

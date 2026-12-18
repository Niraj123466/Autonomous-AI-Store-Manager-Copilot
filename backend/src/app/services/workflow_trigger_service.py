"""WorkflowTriggerService for managing manual, scheduled, and event triggers (Phase 3 C.4)."""

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from app.core.deps import AuthenticatedContext
from app.models.activity import ActivityDefinition
from app.models.store import Store
from app.models.workflow import WorkflowDefinition, WorkflowTrigger
from app.repositories.workflow_repository import WorkflowRepository
from app.services import audit_service, simulated_clock_service
from app.services.workflow_cron import (
    CronExpressionError,
    next_cron_fire_time,
    validate_cron_expression,
)
from app.services.workflow_service import (
    WorkflowConflictError,
    WorkflowForbiddenError,
    WorkflowNotFoundError,
    WorkflowValidationAPIError,
)

SUPPORTED_BUSINESS_EVENT_TYPES: frozenset[str] = frozenset(
    {
        "monitoring.finding.created",
        "inventory.below_reorder",
        "erp.purchase_order.overdue",
        "pos.sales_shortfall",
        "hr.shift_coverage_gap",
        "simulation.event_replayed",
    }
)
_ALLOWED_TRIGGER_TYPES = frozenset({"manual", "schedule", "business_event"})
_ALLOWED_CLOCK_MODES = frozenset({"simulated", "wall_utc"})


class WorkflowTriggerService:
    """Manages CRUD, validation, version pinning, and enable/disable for workflow triggers."""

    def __init__(self, db: Session) -> None:
        self.db = db
        self.repo = WorkflowRepository(db)

    @staticmethod
    def _validate_filter_and_input(
        event_filter: dict[str, Any], default_input: dict[str, Any]
    ) -> None:
        if len(event_filter) > 16:
            raise WorkflowValidationAPIError("event_filter_json cannot exceed 16 keys.")
        for k, v in event_filter.items():
            if not isinstance(k, str) or not k or k.startswith("__"):
                raise WorkflowValidationAPIError(f"Invalid event_filter key: {k!r}")
            if not isinstance(v, (str, int, float, bool)):
                raise WorkflowValidationAPIError(
                    f"event_filter['{k}'] must be a primitive (str, int, float, bool)."
                )
        for k in default_input:
            if k in {"organization_id", "store_id", "actor_role", "actor_user_id", "scope_mode"}:
                raise WorkflowValidationAPIError(
                    f"default_input_json cannot override reserved security field '{k}'."
                )

    def resolve_pinned_workflow(
        self,
        *,
        organization_id: uuid.UUID,
        activity_definition_id: uuid.UUID,
        workflow_definition_id: uuid.UUID | None,
    ) -> WorkflowDefinition:
        """Resolve and verify a published WorkflowDefinition without silent fallback."""
        act_def = self.db.get(ActivityDefinition, activity_definition_id)
        if act_def is None or (
            act_def.organization_id is not None and act_def.organization_id != organization_id
        ):
            raise WorkflowValidationAPIError("Invalid activity_definition_id for organization.")

        wf: WorkflowDefinition | None = None
        if workflow_definition_id is not None:
            wf = self.repo.get_definition_by_id(workflow_definition_id)
        elif act_def.active_version_id is not None:
            candidates = self.repo.list_definitions(
                organization_id=organization_id, status="published"
            )
            wf = next(
                (c for c in candidates if c.activity_version_id == act_def.active_version_id),
                None,
            )

        if wf is None:
            raise WorkflowValidationAPIError(
                "No published workflow_definition found for trigger."
            )
        if wf.organization_id is not None and wf.organization_id != organization_id:
            raise WorkflowForbiddenError("Cannot pin cross-organization workflow definition.")
        if wf.status != "published":
            raise WorkflowConflictError(
                f"Trigger requires a published workflow_definition (got '{wf.status}')."
            )
        return wf

    def list_triggers(
        self,
        ctx: AuthenticatedContext,
        *,
        store_id: uuid.UUID | None = None,
        activity_definition_id: uuid.UUID | None = None,
        enabled_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> list[WorkflowTrigger]:
        effective_store = store_id if ctx.role == "Administrator" else ctx.store_id
        if ctx.role != "Administrator" and store_id is not None and store_id != ctx.store_id:
            raise WorkflowForbiddenError("Cross-store trigger access is forbidden.")
        rows = self.repo.list_triggers(
            organization_id=ctx.organization_id,
            store_id=effective_store,
            activity_definition_id=activity_definition_id,
            enabled_only=enabled_only,
        )
        return rows[offset : offset + limit]

    def get_trigger(self, ctx: AuthenticatedContext, trigger_id: uuid.UUID) -> WorkflowTrigger:
        trig = self.repo.get_trigger_by_id(trigger_id)
        if trig is None:
            raise WorkflowNotFoundError("Workflow trigger not found.")
        if trig.organization_id != ctx.organization_id:
            raise WorkflowForbiddenError("Cross-organization trigger access is forbidden.")
        if ctx.role != "Administrator" and trig.store_id != ctx.store_id:
            raise WorkflowForbiddenError("Cross-store trigger access is forbidden.")
        return trig

    def create_trigger(
        self,
        ctx: AuthenticatedContext,
        *,
        activity_definition_id: uuid.UUID,
        workflow_definition_id: uuid.UUID | None,
        trigger_type: str,
        store_id: uuid.UUID | None = None,
        is_enabled: bool = True,
        schedule_cron: str | None = None,
        schedule_clock_mode: str = "simulated",
        event_type: str | None = None,
        event_filter_json: dict[str, Any] | None = None,
        default_input_json: dict[str, Any] | None = None,
        cooldown_seconds: int = 300,
    ) -> WorkflowTrigger:
        if ctx.role != "Administrator":
            if store_id is not None and store_id != ctx.store_id:
                raise WorkflowForbiddenError("Managers can only create triggers for their store.")
            target_store = ctx.store_id
        else:
            target_store = store_id
        if ctx.role != "Administrator" and target_store is None:
            raise WorkflowForbiddenError("Managers can only create triggers for their store.")
        if target_store is not None:
            store = self.db.get(Store, target_store)
            if store is None or store.organization_id != ctx.organization_id:
                raise WorkflowValidationAPIError("Invalid store_id for organization.")

        if trigger_type not in _ALLOWED_TRIGGER_TYPES:
            raise WorkflowValidationAPIError(f"Unsupported trigger_type: {trigger_type!r}")
        if schedule_clock_mode not in _ALLOWED_CLOCK_MODES:
            raise WorkflowValidationAPIError(
                f"Unsupported schedule_clock_mode: {schedule_clock_mode!r}"
            )
        if cooldown_seconds < 0:
            raise WorkflowValidationAPIError("cooldown_seconds must be >= 0.")

        evt_filter = dict(event_filter_json or {})
        def_input = dict(default_input_json or {})
        self._validate_filter_and_input(evt_filter, def_input)

        pinned_wf = self.resolve_pinned_workflow(
            organization_id=ctx.organization_id,
            activity_definition_id=activity_definition_id,
            workflow_definition_id=workflow_definition_id,
        )

        next_fire: datetime | None = None
        if trigger_type == "schedule":
            if not schedule_cron:
                raise WorkflowValidationAPIError("schedule_cron is required for schedule triggers.")
            try:
                validate_cron_expression(schedule_cron)
                now_ref = (
                    simulated_clock_service.get_current_time(self.db, target_store)
                    if schedule_clock_mode == "simulated" and target_store is not None
                    else datetime.now(UTC)
                )
                tz_name = "UTC"
                if target_store is not None:
                    st = self.db.get(Store, target_store)
                    if st is not None:
                        tz_name = st.timezone
                next_fire = next_cron_fire_time(schedule_cron, after=now_ref, tz_name=tz_name)
            except CronExpressionError as exc:
                raise WorkflowValidationAPIError(str(exc)) from exc

        if trigger_type == "business_event" and (
            not event_type or event_type not in SUPPORTED_BUSINESS_EVENT_TYPES
        ):
            raise WorkflowValidationAPIError(
                f"Unsupported business event_type: {event_type!r}"
            )

        trig = WorkflowTrigger(
            organization_id=ctx.organization_id,
            store_id=target_store,
            activity_definition_id=activity_definition_id,
            workflow_definition_id=pinned_wf.id,
            trigger_type=trigger_type,
            is_enabled=is_enabled,
            schedule_cron=schedule_cron,
            schedule_clock_mode=schedule_clock_mode,
            event_type=event_type,
            event_filter_json=evt_filter,
            default_input_json=def_input,
            cooldown_seconds=cooldown_seconds,
            next_fire_at=next_fire,
            created_by_user_id=ctx.user_id,
        )
        self.repo.create_trigger(trig)

        audit_service.record_event(
            self.db,
            event_type="workflow.trigger.created",
            outcome="success",
            visibility_scope="store_policy_permitted",
            organization_id=ctx.organization_id,
            store_id=target_store,
            actor_user_id=ctx.user_id,
            actor_role=ctx.role,
            target_type="workflow_trigger",
            target_id=str(trig.id),
            details={"trigger_type": trigger_type, "workflow_definition_id": str(pinned_wf.id)},
        )
        return trig

    def update_trigger(
        self,
        ctx: AuthenticatedContext,
        trigger_id: uuid.UUID,
        *,
        schedule_cron: str | None = None,
        cooldown_seconds: int | None = None,
        event_filter_json: dict[str, Any] | None = None,
        default_input_json: dict[str, Any] | None = None,
        workflow_definition_id: uuid.UUID | None = None,
    ) -> WorkflowTrigger:
        trig = self.get_trigger(ctx, trigger_id)
        if (
            workflow_definition_id is not None
            and workflow_definition_id != trig.workflow_definition_id
        ):
            new_wf = self.resolve_pinned_workflow(
                organization_id=ctx.organization_id,
                activity_definition_id=trig.activity_definition_id,
                workflow_definition_id=workflow_definition_id,
            )
            if trig.workflow_definition_id is not None:
                old_wf = self.repo.get_definition_by_id(trig.workflow_definition_id)
                if old_wf is not None and old_wf.workflow_key != new_wf.workflow_key:
                    raise WorkflowConflictError(
                        "Cannot switch trigger to an incompatible workflow_key."
                    )
            trig.workflow_definition_id = new_wf.id

        if schedule_cron is not None:
            if trig.trigger_type != "schedule":
                raise WorkflowValidationAPIError("schedule_cron only applies to schedule triggers.")
            try:
                validate_cron_expression(schedule_cron)
            except CronExpressionError as exc:
                raise WorkflowValidationAPIError(str(exc)) from exc
            trig.schedule_cron = schedule_cron

        if cooldown_seconds is not None:
            if cooldown_seconds < 0:
                raise WorkflowValidationAPIError("cooldown_seconds must be >= 0.")
            trig.cooldown_seconds = cooldown_seconds

        new_filter = (
            dict(event_filter_json)
            if event_filter_json is not None
            else dict(trig.event_filter_json)
        )
        new_input = (
            dict(default_input_json)
            if default_input_json is not None
            else dict(trig.default_input_json)
        )
        self._validate_filter_and_input(new_filter, new_input)
        trig.event_filter_json = new_filter
        trig.default_input_json = new_input
        trig.updated_at = datetime.now(UTC)
        self.db.flush()

        audit_service.record_event(
            self.db,
            event_type="workflow.trigger.updated",
            outcome="success",
            visibility_scope="store_policy_permitted",
            organization_id=ctx.organization_id,
            store_id=trig.store_id,
            actor_user_id=ctx.user_id,
            actor_role=ctx.role,
            target_type="workflow_trigger",
            target_id=str(trig.id),
        )
        return trig

    def set_trigger_enabled(
        self, ctx: AuthenticatedContext, trigger_id: uuid.UUID, *, enabled: bool
    ) -> WorkflowTrigger:
        trig = self.get_trigger(ctx, trigger_id)
        if enabled:
            self.resolve_pinned_workflow(
                organization_id=ctx.organization_id,
                activity_definition_id=trig.activity_definition_id,
                workflow_definition_id=trig.workflow_definition_id,
            )
        trig.is_enabled = enabled
        trig.updated_at = datetime.now(UTC)
        self.db.flush()
        audit_service.record_event(
            self.db,
            event_type="workflow.trigger.enabled" if enabled else "workflow.trigger.disabled",
            outcome="success",
            visibility_scope="store_policy_permitted",
            organization_id=ctx.organization_id,
            store_id=trig.store_id,
            actor_user_id=ctx.user_id,
            actor_role=ctx.role,
            target_type="workflow_trigger",
            target_id=str(trig.id),
        )
        return trig

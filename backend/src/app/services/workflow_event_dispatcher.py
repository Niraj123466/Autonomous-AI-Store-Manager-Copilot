"""Minimal, extensible Business-Event Dispatcher for workflows (Phase 3 C.4)."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models.workflow import WorkflowExecution, WorkflowTrigger
from app.observability.propagation import TRACE_CONTEXT_KEY
from app.services import audit_service
from app.services.workflow_service import (
    WorkflowConflictError,
    WorkflowService,
    WorkflowValidationAPIError,
)
from app.services.workflow_trigger_service import (
    SUPPORTED_BUSINESS_EVENT_TYPES,
    WorkflowTriggerService,
)

_RESERVED_CONTEXT_KEYS = frozenset(
    {
        "organization_id",
        "store_id",
        "actor_role",
        "actor_user_id",
        "scope_mode",
        "security_context",
        TRACE_CONTEXT_KEY,
    }
)


class WorkflowEventDispatcher:
    """Matches enabled business_event triggers, filters payloads, and creates executions."""

    def __init__(self, db: Session) -> None:
        self.db = db
        self._wf_svc = WorkflowService(db)
        self._trig_svc = WorkflowTriggerService(db)

    @staticmethod
    def _sanitize_payload(payload: dict[str, Any]) -> dict[str, Any]:
        if len(payload) > 64:
            raise WorkflowValidationAPIError("Business event payload exceeds 64 top-level keys.")
        return {k: v for k, v in payload.items() if k not in _RESERVED_CONTEXT_KEYS}

    @staticmethod
    def _matches_filter(event_filter: dict[str, Any], payload: dict[str, Any]) -> bool:
        for key, expected in event_filter.items():
            if key not in payload or payload[key] != expected:
                return False
        return True

    def dispatch_event(
        self,
        *,
        organization_id: uuid.UUID,
        store_id: uuid.UUID,
        event_type: str,
        source_event_id: str,
        payload: dict[str, Any] | None = None,
        occurred_at: datetime | None = None,
    ) -> list[WorkflowExecution]:
        """Validate, filter, deduplicate, and instantiate workflows for a business event."""
        if event_type not in SUPPORTED_BUSINESS_EVENT_TYPES:
            raise WorkflowValidationAPIError(f"Unsupported business event_type: {event_type!r}")
        if not source_event_id or len(source_event_id) > 64:
            raise WorkflowValidationAPIError("source_event_id must be 1..64 characters.")

        clean_payload = self._sanitize_payload(dict(payload or {}))
        now = occurred_at or datetime.now(UTC)

        triggers = list(
            self.db.scalars(
                select(WorkflowTrigger)
                .where(
                    WorkflowTrigger.organization_id == organization_id,
                    WorkflowTrigger.trigger_type == "business_event",
                    WorkflowTrigger.event_type == event_type,
                    WorkflowTrigger.is_enabled.is_(True),
                    or_(
                        WorkflowTrigger.store_id.is_(None),
                        WorkflowTrigger.store_id == store_id,
                    ),
                )
                .order_by(WorkflowTrigger.created_at.asc())
            ).all()
        )

        created_executions: list[WorkflowExecution] = []
        for trig in triggers:
            if not self._matches_filter(trig.event_filter_json or {}, clean_payload):
                continue

            if (
                trig.last_fired_at is not None
                and trig.cooldown_seconds > 0
                and (now - trig.last_fired_at) < timedelta(seconds=trig.cooldown_seconds)
            ):
                continue

            try:
                pinned_wf = self._trig_svc.resolve_pinned_workflow(
                    organization_id=organization_id,
                    activity_definition_id=trig.activity_definition_id,
                    workflow_definition_id=trig.workflow_definition_id,
                )
            except (WorkflowConflictError, WorkflowValidationAPIError) as exc:
                audit_service.record_event(
                    self.db,
                    event_type="workflow.event.dispatch_failed",
                    outcome="failure",
                    visibility_scope="admin_only",
                    organization_id=organization_id,
                    store_id=store_id,
                    actor_user_id=None,
                    actor_role="system_worker",
                    target_type="workflow_trigger",
                    target_id=str(trig.id),
                    details={"event_type": event_type, "error": str(exc)[:300]},
                )
                continue

            merged_input = {**dict(trig.default_input_json or {}), "event": clean_payload}
            idem_key = f"event:{trig.id}:{store_id}:{source_event_id}"

            exe, deduplicated = self._wf_svc.instantiate_execution(
                workflow_definition=pinned_wf,
                organization_id=organization_id,
                store_id=store_id,
                trigger_type="business_event",
                idempotency_key=idem_key,
                input_context=merged_input,
                workflow_trigger_id=trig.id,
                activity_definition_id=trig.activity_definition_id,
                triggered_by_user_id=None,
            )
            if not deduplicated:
                trig.last_fired_at = now
                trig.updated_at = now
                created_executions.append(exe)
                audit_service.record_event(
                    self.db,
                    event_type="workflow.event.dispatched",
                    outcome="success",
                    visibility_scope="store_policy_permitted",
                    organization_id=organization_id,
                    store_id=store_id,
                    actor_user_id=None,
                    actor_role="system_worker",
                    target_type="workflow_execution",
                    target_id=str(exe.id),
                    details={
                        "trigger_id": str(trig.id),
                        "event_type": event_type,
                        "source_event_id": source_event_id,
                    },
                )
        self.db.flush()
        return created_executions


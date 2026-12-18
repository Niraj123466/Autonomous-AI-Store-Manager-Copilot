"""Chronological, idempotent Timestamped Event Replay service (PLAT-05)."""

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.exceptions import DomainValidationError
from app.adapters.simulated.erp_adapter import SimulatedERPAdapter
from app.adapters.simulated.hr_adapter import SimulatedHRAdapter
from app.adapters.simulated.pos_adapter import SimulatedPOSAdapter
from app.adapters.simulated.task_desk_adapter import SimulatedTaskServiceDeskAdapter
from app.adapters.simulated.wms_adapter import SimulatedWMSAdapter
from app.models.simulation import SimulatedEvent
from app.models.store import Store
from app.services import audit_service, simulated_clock_service


def list_events(
    db: Session,
    *,
    store_id: uuid.UUID,
    status: str | None = None,
) -> list[SimulatedEvent]:
    """List simulated events for a store in chronological order."""
    stmt = (
        select(SimulatedEvent)
        .where(SimulatedEvent.store_id == store_id)
        .order_by(SimulatedEvent.scheduled_at.asc(), SimulatedEvent.created_at.asc())
    )
    if status is not None:
        stmt = stmt.where(SimulatedEvent.status == status)
    return list(db.scalars(stmt).all())


def register_events(
    db: Session,
    *,
    store_id: uuid.UUID,
    events: list[dict[str, Any]],
    actor_user_id: uuid.UUID | None = None,
    actor_role: str | None = None,
) -> tuple[list[SimulatedEvent], int]:
    """Idempotently register timestamped events keyed by (store_id, event_key)."""
    created_or_existing: list[SimulatedEvent] = []
    skipped_duplicates = 0

    for item in events:
        event_key = str(item["event_key"])
        existing = db.scalar(
            select(SimulatedEvent).where(
                SimulatedEvent.store_id == store_id,
                SimulatedEvent.event_key == event_key,
            )
        )
        if existing is not None:
            skipped_duplicates += 1
            created_or_existing.append(existing)
            continue

        sched = item["scheduled_at"]
        if sched.tzinfo is None:
            sched = sched.replace(tzinfo=UTC)

        ev = SimulatedEvent(
            store_id=store_id,
            event_key=event_key,
            event_type=str(item["event_type"]),
            scheduled_at=sched,
            payload_json=dict(item.get("payload") or {}),
            status="pending",
            is_out_of_order=False,
        )
        db.add(ev)
        db.flush()
        created_or_existing.append(ev)

    store = db.scalar(select(Store).where(Store.id == store_id))
    audit_service.record_event(
        db,
        event_type="simulation.events_registered",
        outcome="success",
        visibility_scope="admin_only",
        organization_id=store.organization_id if store else None,
        store_id=store_id,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        target_type="simulated_event",
        details={
            "total_submitted": len(events),
            "skipped_duplicates": skipped_duplicates,
        },
    )
    return created_or_existing, skipped_duplicates


def replay_events(
    db: Session,
    *,
    store_id: uuid.UUID,
    target_time: datetime | None = None,
    actor_user_id: uuid.UUID | None = None,
    actor_role: str | None = None,
) -> dict[str, Any]:
    """Replay pending events in chronological order with per-event SAVEPOINT isolation."""
    if target_time is not None and target_time.tzinfo is None:
        target_time = target_time.replace(tzinfo=UTC)

    stmt = (
        select(SimulatedEvent)
        .where(
            SimulatedEvent.store_id == store_id,
            SimulatedEvent.status == "pending",
        )
        .order_by(
            SimulatedEvent.scheduled_at.asc(),
            SimulatedEvent.created_at.asc(),
            SimulatedEvent.id.asc(),
        )
    )
    if target_time is not None:
        stmt = stmt.where(SimulatedEvent.scheduled_at <= target_time)

    pending = list(db.scalars(stmt).all())
    processed_count = 0
    failed_count = 0
    out_of_order_count = 0
    processed_events: list[SimulatedEvent] = []

    store = db.scalar(select(Store).where(Store.id == store_id))
    org_id = store.organization_id if store else None

    for ev in pending:
        current_sim = simulated_clock_service.get_current_time(db, store_id)
        is_ooo = ev.scheduled_at < current_sim

        try:
            with db.begin_nested():
                if ev.scheduled_at > current_sim:
                    simulated_clock_service.advance_clock(
                        db,
                        store_id=store_id,
                        target_time=ev.scheduled_at,
                        actor_user_id=actor_user_id,
                        actor_role=actor_role,
                    )
                _dispatch_event(
                    db,
                    store_id=store_id,
                    event=ev,
                    actor_user_id=actor_user_id,
                    actor_role=actor_role,
                )
                ev.status = "processed"
                ev.is_out_of_order = is_ooo
                ev.processed_at = simulated_clock_service.get_current_time(db, store_id)
                ev.error_message = None
                db.flush()

            processed_count += 1
            if is_ooo:
                out_of_order_count += 1
            audit_service.record_event(
                db,
                event_type="simulation.event_processed",
                outcome="success",
                visibility_scope="store_policy_permitted",
                organization_id=org_id,
                store_id=store_id,
                actor_user_id=actor_user_id,
                actor_role=actor_role,
                target_type="simulated_event",
                target_id=str(ev.id),
                details={
                    "event_key": ev.event_key,
                    "event_type": ev.event_type,
                    "is_out_of_order": is_ooo,
                },
            )
            if org_id is not None:
                try:
                    from app.services.workflow_event_dispatcher import WorkflowEventDispatcher

                    with db.begin_nested():
                        WorkflowEventDispatcher(db).dispatch_event(
                            organization_id=org_id,
                            store_id=store_id,
                            event_type="simulation.event_replayed",
                            source_event_id=str(ev.id),
                            payload={
                                "event_id": str(ev.id),
                                "event_key": ev.event_key,
                                "simulated_event_type": ev.event_type,
                                "is_out_of_order": is_ooo,
                            },
                            occurred_at=ev.processed_at,
                        )
                except Exception:
                    pass
        except Exception as exc:
            # SAVEPOINT rolled back automatically; mark event failed in outer transaction
            ev.status = "failed"
            ev.is_out_of_order = is_ooo
            ev.processed_at = simulated_clock_service.get_current_time(db, store_id)
            ev.error_message = str(exc)
            db.flush()
            failed_count += 1
            audit_service.record_event(
                db,
                event_type="simulation.event_failed",
                outcome="failure",
                visibility_scope="admin_only",
                organization_id=org_id,
                store_id=store_id,
                actor_user_id=actor_user_id,
                actor_role=actor_role,
                target_type="simulated_event",
                target_id=str(ev.id),
                details={"event_key": ev.event_key, "error": str(exc)},
            )

        processed_events.append(ev)

    final_sim_time = simulated_clock_service.get_current_time(db, store_id)
    if processed_count > 0:
        store = db.scalar(select(Store).where(Store.id == store_id))
        if store is not None:
            from app.services.monitoring_service import MonitoringService

            all_ooo = out_of_order_count == processed_count
            MonitoringService().run_evaluation(
                db,
                store=store,
                trigger_type="event_replay",
                triggered_by_user_id=actor_user_id,
                actor_role=actor_role,
                evaluated_at_sim_time=final_sim_time,
                is_out_of_order_replay=all_ooo,
                commit=False,
            )

    return {
        "processed_count": processed_count,
        "skipped_duplicate_count": 0,
        "failed_count": failed_count,
        "out_of_order_count": out_of_order_count,
        "final_sim_time": final_sim_time,
        "events": processed_events,
    }


def _dispatch_event(
    db: Session,
    *,
    store_id: uuid.UUID,
    event: SimulatedEvent,
    actor_user_id: uuid.UUID | None,
    actor_role: str | None,
) -> None:
    p = event.payload_json
    etype = event.event_type

    if etype in {"pos.sale", "pos.return"}:
        tx_type = "sale" if etype == "pos.sale" else "return"
        items = [
            {
                "sku_id": uuid.UUID(str(item["sku_id"])),
                "quantity": int(item["quantity"]),
                "unit_price": item.get("unit_price"),
            }
            for item in p["items"]
        ]
        SimulatedPOSAdapter(db).record_transaction(
            store_id=store_id,
            transaction_ref=str(p.get("transaction_ref", event.event_key)),
            transaction_type=tx_type,
            items=items,
            occurred_at=event.scheduled_at,
            notes=p.get("notes"),
            actor_user_id=actor_user_id,
            actor_role=actor_role,
        )
    elif etype == "wms.stock_adjustment":
        SimulatedWMSAdapter(db).adjust_inventory(
            store_id=store_id,
            warehouse_id=uuid.UUID(str(p["warehouse_id"])),
            sku_id=uuid.UUID(str(p["sku_id"])),
            quantity_delta=int(p["quantity_delta"]),
            location=str(p["location"]),
            reason=str(p.get("reason", f"Event {event.event_key}")),
            reference_id=event.event_key,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
        )
    elif etype == "erp.delivery_received":
        SimulatedERPAdapter(db).update_purchase_order_status(
            store_id=store_id,
            po_id=uuid.UUID(str(p["po_id"])),
            new_status="received",
            target_warehouse_id=(
                uuid.UUID(str(p["target_warehouse_id"]))
                if p.get("target_warehouse_id")
                else None
            ),
            actor_user_id=actor_user_id,
            actor_role=actor_role,
        )
    elif etype == "hr.shift_absent":
        SimulatedHRAdapter(db).update_shift_status(
            store_id=store_id,
            shift_id=uuid.UUID(str(p["shift_id"])),
            new_status="absent",
            actor_user_id=actor_user_id,
            actor_role=actor_role,
        )
    elif etype == "desk.customer_complaint":
        cmp_dict = SimulatedTaskServiceDeskAdapter(db).record_complaint(
            store_id=store_id,
            complaint_ref=str(p.get("complaint_ref", event.event_key)),
            category=str(p["category"]),
            description=str(p["description"]),
            severity=str(p["severity"]),
            customer_name=p.get("customer_name"),
            reported_at=event.scheduled_at,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
        )
        from app.models.autonomous_execution import AutonomousExecutionJob
        from app.repositories.autonomous_execution_repository import AutonomousExecutionRepository

        store_obj = db.scalar(select(Store).where(Store.id == store_id))
        if store_obj is not None:
            cmp_id = uuid.UUID(str(cmp_dict["id"]))
            AutonomousExecutionRepository().enqueue_job_idempotent(
                db,
                AutonomousExecutionJob(
                    organization_id=store_obj.organization_id,
                    store_id=store_id,
                    activity_code="AUT-22",
                    classification="A",
                    trigger_type="event_replay",
                    source_ref_type="customer_complaint",
                    source_ref_id=str(cmp_id),
                    idempotency_key=f"aut22:complaint:{cmp_id}",
                    status="queued",
                    lifecycle_stage="detection",
                    payload_json={"complaint_id": str(cmp_id)},
                    triggered_at_sim_time=event.scheduled_at,
                ),
            )
    elif etype == "desk.task_created":
        due_at = datetime.fromisoformat(str(p["due_at"]))
        SimulatedTaskServiceDeskAdapter(db).create_task(
            store_id=store_id,
            task_ref=str(p.get("task_ref", event.event_key)),
            title=str(p["title"]),
            description=str(p["description"]),
            priority=str(p["priority"]),
            due_at=due_at,
            assigned_employee_id=(
                uuid.UUID(str(p["assigned_employee_id"]))
                if p.get("assigned_employee_id")
                else None
            ),
            actor_user_id=actor_user_id,
            actor_role=actor_role,
        )
    elif etype == "desk.task_completed":
        from app.models.task_desk import OperationalTask
        from app.repositories.autonomous_execution_repository import AutonomousExecutionRepository

        task_id_raw = p.get("task_id")
        task_ref_raw = p.get("task_ref")
        task_obj: OperationalTask | None = None
        if task_id_raw is not None:
            task_obj = db.scalar(
                select(OperationalTask).where(
                    OperationalTask.store_id == store_id,
                    OperationalTask.id == uuid.UUID(str(task_id_raw)),
                )
            )
        elif task_ref_raw is not None:
            task_obj = db.scalar(
                select(OperationalTask).where(
                    OperationalTask.store_id == store_id,
                    OperationalTask.task_ref == str(task_ref_raw),
                )
            )
        if task_obj is None:
            raise DomainValidationError("Referenced OperationalTask not found for completion.")

        if task_obj.status in {"open", "in_progress"}:
            SimulatedTaskServiceDeskAdapter(db).update_task(
                store_id=store_id,
                task_id=task_obj.id,
                status="completed",
                actor_user_id=actor_user_id,
                actor_role=actor_role,
            )
        awaiting_job = AutonomousExecutionRepository().get_awaiting_job_by_task_id(
            db, store_id=store_id, linked_task_id=task_obj.id
        )
        if awaiting_job is not None:
            awaiting_job.status = "queued"
            awaiting_job.lifecycle_stage = "execution"
            awaiting_job.lease_owner = None
            awaiting_job.lease_expires_at = None
            awaiting_job.updated_at = datetime.now(UTC)
            db.flush()
    else:
        raise DomainValidationError(f"Unsupported simulated event_type: {etype!r}")


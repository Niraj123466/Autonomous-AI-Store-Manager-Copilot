"""Deterministic MON-10 prioritization engine for unresolved issues & overdue tasks."""

import uuid
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.adapters.simulated.task_desk_adapter import SimulatedTaskServiceDeskAdapter
from app.repositories.monitoring_repository import MonitoringRepository
from app.schemas.monitoring import (
    PrioritizationPolicy,
    PrioritizedIssueOut,
    PrioritizedIssuesResponse,
)


def rank_unresolved_issues(
    db: Session,
    *,
    store_id: uuid.UUID,
    sim_now: datetime,
    policy: PrioritizationPolicy,
    repository: MonitoringRepository | None = None,
    include_tasks: bool = True,
    limit: int = 50,
) -> PrioritizedIssuesResponse:
    """Deterministically rank findings, overdue tasks, and eligible service tickets."""
    repo = repository or MonitoringRepository()
    weights = policy.severity_weights
    candidates: list[PrioritizedIssueOut] = []

    # 1. Active MonitoringFindings (status IN ('open', 'acknowledged'))
    findings = repo.list_findings(
        db,
        store_id=store_id,
        statuses=("open", "acknowledged"),
        limit=500,
    )
    for f in findings:
        base_score = float(weights.get(f.severity, 50.0))
        hours_open = max(0.0, (sim_now - f.first_detected_at).total_seconds() / 3600.0)
        urgency = min(
            policy.max_urgency_score,
            base_score + min(15.0, hours_open * 0.5),
        )
        impact = base_score
        composite = round(
            policy.urgency_weight * urgency + policy.impact_weight * impact,
            2,
        )
        candidates.append(
            PrioritizedIssueOut(
                rank=0,
                source_type="monitoring_finding",
                source_id=str(f.id),
                activity_id=f.activity_id,
                title=f.title,
                severity_or_priority=f.severity,
                status=f.status,
                urgency_score=round(urgency, 2),
                impact_score=round(impact, 2),
                composite_priority_score=composite,
                due_or_detected_at=f.first_detected_at,
                details={
                    "dedup_key": f.dedup_key,
                    "business_impact": f.business_impact,
                },
            )
        )

    if include_tasks:
        desk = SimulatedTaskServiceDeskAdapter(db)

        # 2. Overdue OperationalTasks: status IN ('open', 'in_progress') AND due_at < sim_now
        tasks = desk.list_tasks(store_id=store_id)
        for t in tasks:
            if t["status"] not in {"open", "in_progress"}:
                continue
            due_at = t["due_at"]
            if due_at.tzinfo is None:
                due_at = due_at.replace(tzinfo=UTC)
            if due_at >= sim_now:
                continue

            overdue_hours = max(0.0, (sim_now - due_at).total_seconds() / 3600.0)
            impact = float(weights.get(t["priority"], 50.0))
            urgency = min(
                policy.max_urgency_score,
                policy.overdue_task_base_urgency + overdue_hours * policy.overdue_hour_boost,
            )
            composite = round(
                policy.urgency_weight * urgency + policy.impact_weight * impact,
                2,
            )
            candidates.append(
                PrioritizedIssueOut(
                    rank=0,
                    source_type="operational_task",
                    source_id=str(t["id"]),
                    activity_id=None,
                    title=t["title"],
                    severity_or_priority=t["priority"],
                    status=t["status"],
                    urgency_score=round(urgency, 2),
                    impact_score=round(impact, 2),
                    composite_priority_score=composite,
                    due_or_detected_at=due_at,
                    details={
                        "task_ref": t["task_ref"],
                        "overdue_hours": round(overdue_hours, 2),
                        "escalation_level": t["escalation_level"],
                    },
                )
            )

        # 3. Unresolved / Overdue ServiceTickets:
        # status IN ('open', 'in_progress', 'escalated') AND
        # (sla_due_at < sim_now OR status == 'escalated' OR priority IN ('high', 'critical'))
        tickets = desk.list_tickets(store_id=store_id)
        for tk in tickets:
            if tk["status"] not in {"open", "in_progress", "escalated"}:
                continue
            sla_due = tk["sla_due_at"]
            if sla_due.tzinfo is None:
                sla_due = sla_due.replace(tzinfo=UTC)
            is_overdue = sla_due < sim_now
            if not (
                is_overdue
                or tk["status"] == "escalated"
                or tk["priority"] in {"high", "critical"}
            ):
                continue

            impact = float(weights.get(tk["priority"], 50.0))
            if is_overdue:
                overdue_hours = max(0.0, (sim_now - sla_due).total_seconds() / 3600.0)
                urgency = min(
                    policy.max_urgency_score,
                    policy.overdue_task_base_urgency + overdue_hours * policy.overdue_hour_boost,
                )
            else:
                overdue_hours = 0.0
                urgency = min(
                    policy.max_urgency_score,
                    impact + (10.0 if tk["status"] == "escalated" else 0.0),
                )
            composite = round(
                policy.urgency_weight * urgency + policy.impact_weight * impact,
                2,
            )
            candidates.append(
                PrioritizedIssueOut(
                    rank=0,
                    source_type="service_ticket",
                    source_id=str(tk["id"]),
                    activity_id=None,
                    title=tk["title"],
                    severity_or_priority=tk["priority"],
                    status=tk["status"],
                    urgency_score=round(urgency, 2),
                    impact_score=round(impact, 2),
                    composite_priority_score=composite,
                    due_or_detected_at=sla_due,
                    details={
                        "ticket_ref": tk["ticket_ref"],
                        "assigned_queue": tk["assigned_queue"],
                        "overdue_hours": round(overdue_hours, 2),
                    },
                )
            )

    # Deterministic sort + tie-breaking
    candidates.sort(
        key=lambda item: (
            -item.composite_priority_score,
            -item.urgency_score,
            -item.impact_score,
            item.source_type,
            item.source_id,
        )
    )
    limited = candidates[:limit]
    ranked = [
        item.model_copy(update={"rank": idx})
        for idx, item in enumerate(limited, start=1)
    ]
    return PrioritizedIssuesResponse(
        store_id=store_id,
        evaluated_at_sim_time=sim_now,
        total_items=len(candidates),
        items=ranked,
    )

"""PostgreSQL repository for Proactive Monitoring (flush-only; caller owns transaction)."""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.models.monitoring import MonitoringFinding, MonitoringRun, MonitoringState


@dataclass(frozen=True)
class DetectedFindingInput:
    """Normalized finding payload produced by deterministic evaluators."""

    activity_id: str
    dedup_key: str
    target_entity_type: str
    target_entity_id: str
    severity: str
    title: str
    business_impact: str
    evidence_json: dict[str, Any]
    recommended_actions_json: list[dict[str, Any]]


class MonitoringRepository:
    """Data-access layer for monitoring_states, monitoring_runs, and monitoring_findings.

    All methods flush without committing so the caller (MonitoringService) retains the
    per-store `FOR UPDATE` row lock across the entire evaluation transaction.
    """

    def ensure_and_lock_state(
        self,
        db: Session,
        *,
        organization_id: uuid.UUID,
        store_id: uuid.UUID,
    ) -> MonitoringState:
        """Ensure 1:1 MonitoringState row exists for store_id and acquire FOR UPDATE lock."""
        stmt = (
            pg_insert(MonitoringState)
            .values(
                id=uuid.uuid4(),
                organization_id=organization_id,
                store_id=store_id,
                status="active",
            )
            .on_conflict_do_nothing(constraint="uq_monitoring_states_store_id")
        )
        db.execute(stmt)
        db.flush()
        state = db.scalar(
            select(MonitoringState)
            .where(MonitoringState.store_id == store_id)
            .with_for_update()
        )
        assert state is not None
        return state

    def get_state(self, db: Session, *, store_id: uuid.UUID) -> MonitoringState | None:
        """Fetch current MonitoringState without locking."""
        return db.scalar(select(MonitoringState).where(MonitoringState.store_id == store_id))

    def get_run_by_idempotency_key(
        self,
        db: Session,
        *,
        store_id: uuid.UUID,
        idempotency_key: str,
    ) -> MonitoringRun | None:
        """Fetch an existing MonitoringRun by (store_id, idempotency_key)."""
        return db.scalar(
            select(MonitoringRun).where(
                MonitoringRun.store_id == store_id,
                MonitoringRun.idempotency_key == idempotency_key,
            )
        )

    def create_run(
        self,
        db: Session,
        *,
        organization_id: uuid.UUID,
        store_id: uuid.UUID,
        trigger_type: str,
        idempotency_key: str | None,
        triggered_by_user_id: uuid.UUID | None,
        evaluated_at_sim_time: datetime,
        status: str = "running",
    ) -> MonitoringRun:
        """Create and flush a new MonitoringRun with strictly monotonic started_at per store."""
        now = datetime.now(UTC)
        latest = self.get_latest_run(db, store_id=store_id)
        if latest is not None and now <= latest.started_at:
            now = latest.started_at + timedelta(microseconds=1)

        run = MonitoringRun(
            id=uuid.uuid4(),
            organization_id=organization_id,
            store_id=store_id,
            trigger_type=trigger_type,
            idempotency_key=idempotency_key,
            triggered_by_user_id=triggered_by_user_id,
            evaluated_at_sim_time=evaluated_at_sim_time,
            status=status,
            activity_results_json={},
            findings_created=0,
            findings_updated=0,
            findings_resolved=0,
            started_at=now,
        )
        db.add(run)
        db.flush()
        return run

    def finalize_run(
        self,
        db: Session,
        run: MonitoringRun,
        *,
        status: str,
        activity_results_json: dict[str, Any],
        findings_created: int,
        findings_updated: int,
        findings_resolved: int,
        error_summary: str | None = None,
    ) -> MonitoringRun:
        """Update and flush run completion metrics."""
        run.status = status
        run.activity_results_json = activity_results_json
        run.findings_created = findings_created
        run.findings_updated = findings_updated
        run.findings_resolved = findings_resolved
        run.error_summary = error_summary
        run.completed_at = datetime.now(UTC)
        db.flush()
        return run

    def list_runs(
        self,
        db: Session,
        *,
        store_id: uuid.UUID,
        limit: int = 50,
        offset: int = 0,
    ) -> list[MonitoringRun]:
        """List monitoring runs for a store, newest first."""
        stmt = (
            select(MonitoringRun)
            .where(MonitoringRun.store_id == store_id)
            .order_by(MonitoringRun.started_at.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(db.scalars(stmt).all())

    def get_latest_run(self, db: Session, *, store_id: uuid.UUID) -> MonitoringRun | None:
        """Return the most recent monitoring run for a store."""
        return db.scalar(
            select(MonitoringRun)
            .where(MonitoringRun.store_id == store_id)
            .order_by(MonitoringRun.started_at.desc())
            .limit(1)
        )

    def get_active_finding_by_dedup_key(
        self,
        db: Session,
        *,
        store_id: uuid.UUID,
        dedup_key: str,
    ) -> MonitoringFinding | None:
        """Return the active (open or acknowledged) finding for (store_id, dedup_key)."""
        return db.scalar(
            select(MonitoringFinding).where(
                MonitoringFinding.store_id == store_id,
                MonitoringFinding.dedup_key == dedup_key,
                MonitoringFinding.status.in_(("open", "acknowledged")),
            )
        )

    def _is_fresh_observation(
        self,
        db: Session,
        *,
        finding: MonitoringFinding,
        run: MonitoringRun,
        is_out_of_order_replay: bool,
    ) -> bool:
        """Return True iff run is strictly fresher than finding's last observation."""
        if is_out_of_order_replay:
            return False
        if run.evaluated_at_sim_time > finding.last_observed_at:
            return True
        if run.evaluated_at_sim_time < finding.last_observed_at:
            return False
        # Equal simulated timestamp: allow a later distinct evaluation (e.g. manual re-check)
        last_run = db.get(MonitoringRun, finding.last_observed_run_id)
        if last_run is None:
            return True
        return run.started_at > last_run.started_at

    def upsert_active_finding(
        self,
        db: Session,
        *,
        organization_id: uuid.UUID,
        store_id: uuid.UUID,
        run: MonitoringRun,
        item: DetectedFindingInput,
        is_out_of_order_replay: bool = False,
    ) -> tuple[MonitoringFinding, str]:
        """Insert a new open finding or update an existing active finding if observation is fresh.

        Returns (finding, action) where action is 'created' | 'updated' | 'skipped_stale'.
        """
        existing = self.get_active_finding_by_dedup_key(
            db, store_id=store_id, dedup_key=item.dedup_key
        )
        if existing is None:
            finding = MonitoringFinding(
                id=uuid.uuid4(),
                organization_id=organization_id,
                store_id=store_id,
                activity_id=item.activity_id,
                dedup_key=item.dedup_key,
                target_entity_type=item.target_entity_type,
                target_entity_id=item.target_entity_id,
                severity=item.severity,
                status="open",
                title=item.title,
                business_impact=item.business_impact,
                evidence_json=item.evidence_json,
                recommended_actions_json=item.recommended_actions_json,
                first_detected_run_id=run.id,
                last_observed_run_id=run.id,
                first_detected_at=run.evaluated_at_sim_time,
                last_observed_at=run.evaluated_at_sim_time,
            )
            db.add(finding)
            db.flush()
            return finding, "created"

        if not self._is_fresh_observation(
            db,
            finding=existing,
            run=run,
            is_out_of_order_replay=is_out_of_order_replay,
        ):
            return existing, "skipped_stale"

        existing.severity = item.severity
        existing.title = item.title
        existing.business_impact = item.business_impact
        existing.evidence_json = item.evidence_json
        existing.recommended_actions_json = item.recommended_actions_json
        existing.last_observed_run_id = run.id
        existing.last_observed_at = run.evaluated_at_sim_time
        db.flush()
        return existing, "updated"

    def auto_resolve_cleared_findings(
        self,
        db: Session,
        *,
        store_id: uuid.UUID,
        activity_id: str,
        active_dedup_keys: set[str],
        run: MonitoringRun,
        is_out_of_order_replay: bool = False,
    ) -> list[MonitoringFinding]:
        """Auto-resolve open/acknowledged findings for activity_id not in active_dedup_keys.

        Preserves acknowledgement history/actor attribution and skips stale/out-of-order runs.
        """
        if is_out_of_order_replay:
            return []

        candidates = list(
            db.scalars(
                select(MonitoringFinding).where(
                    MonitoringFinding.store_id == store_id,
                    MonitoringFinding.activity_id == activity_id,
                    MonitoringFinding.status.in_(("open", "acknowledged")),
                )
            ).all()
        )
        resolved: list[MonitoringFinding] = []
        for finding in candidates:
            if finding.dedup_key in active_dedup_keys:
                continue
            if not self._is_fresh_observation(
                db,
                finding=finding,
                run=run,
                is_out_of_order_replay=is_out_of_order_replay,
            ):
                continue
            finding.status = "resolved"
            finding.resolved_run_id = run.id
            finding.resolved_at = run.evaluated_at_sim_time
            finding.resolution_evidence_json = {
                "auto_resolved": True,
                "resolved_by_run_id": str(run.id),
                "evaluated_at_sim_time": run.evaluated_at_sim_time.isoformat(),
                "reason": "Underlying condition cleared on subsequent monitoring evaluation.",
            }
            resolved.append(finding)
        if resolved:
            db.flush()
        return resolved

    def list_findings(
        self,
        db: Session,
        *,
        store_id: uuid.UUID,
        status: str | None = None,
        statuses: tuple[str, ...] | None = None,
        activity_id: str | None = None,
        severity: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[MonitoringFinding]:
        """List findings for a store with optional filters."""
        stmt = select(MonitoringFinding).where(MonitoringFinding.store_id == store_id)
        if status is not None:
            stmt = stmt.where(MonitoringFinding.status == status)
        if statuses is not None:
            stmt = stmt.where(MonitoringFinding.status.in_(statuses))
        if activity_id is not None:
            stmt = stmt.where(MonitoringFinding.activity_id == activity_id)
        if severity is not None:
            stmt = stmt.where(MonitoringFinding.severity == severity)
        stmt = (
            stmt.order_by(MonitoringFinding.last_observed_at.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(db.scalars(stmt).all())

    def get_finding(
        self,
        db: Session,
        *,
        store_id: uuid.UUID,
        finding_id: uuid.UUID,
    ) -> MonitoringFinding | None:
        """Fetch a single finding scoped to store_id."""
        return db.scalar(
            select(MonitoringFinding).where(
                MonitoringFinding.id == finding_id,
                MonitoringFinding.store_id == store_id,
            )
        )


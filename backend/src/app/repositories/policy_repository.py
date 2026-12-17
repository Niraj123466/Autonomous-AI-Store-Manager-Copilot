"""Flush-only repository for PolicyDefinition and append-only PolicyEvaluationLog."""

import uuid

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models.policy import PolicyDefinition, PolicyEvaluationLog


class PolicyRepository:
    """Data access layer for policy_definitions and append-only policy_evaluation_logs."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def create_policy(self, policy: PolicyDefinition) -> PolicyDefinition:
        """Persist a new PolicyDefinition (flush only)."""
        self.db.add(policy)
        self.db.flush()
        return policy

    def get_policy_by_id(self, policy_id: uuid.UUID) -> PolicyDefinition | None:
        """Fetch a PolicyDefinition by primary key."""
        return self.db.get(PolicyDefinition, policy_id)

    def list_applicable_policies(
        self,
        *,
        organization_id: uuid.UUID,
        store_id: uuid.UUID | None,
        department: str,
        capability_key: str,
    ) -> list[PolicyDefinition]:
        """Load published policies matching org/store, department, and capability_key."""
        stmt = select(PolicyDefinition).where(
            PolicyDefinition.organization_id == organization_id,
            PolicyDefinition.status == "published",
            or_(
                PolicyDefinition.target_department.is_(None),
                PolicyDefinition.target_department == department,
            ),
            or_(
                PolicyDefinition.target_capability_key.is_(None),
                PolicyDefinition.target_capability_key == capability_key,
            ),
        )
        if store_id is not None:
            stmt = stmt.where(
                or_(
                    PolicyDefinition.store_id.is_(None),
                    PolicyDefinition.store_id == store_id,
                )
            )
        else:
            stmt = stmt.where(PolicyDefinition.store_id.is_(None))

        stmt = stmt.order_by(
            PolicyDefinition.store_id.asc().nulls_first(),
            PolicyDefinition.priority.asc(),
            PolicyDefinition.version_number.desc(),
        )
        return list(self.db.execute(stmt).scalars().all())

    def create_evaluation_log(self, log_entry: PolicyEvaluationLog) -> PolicyEvaluationLog:
        """Append an immutable PolicyEvaluationLog record (flush only; no update/delete)."""
        self.db.add(log_entry)
        self.db.flush()
        return log_entry

    def list_evaluation_logs(
        self,
        *,
        organization_id: uuid.UUID,
        store_id: uuid.UUID | None = None,
        capability_key: str | None = None,
        limit: int = 100,
    ) -> list[PolicyEvaluationLog]:
        """List policy evaluation logs ordered most-recent first."""
        stmt = select(PolicyEvaluationLog).where(
            PolicyEvaluationLog.organization_id == organization_id
        )
        if store_id is not None:
            stmt = stmt.where(PolicyEvaluationLog.store_id == store_id)
        if capability_key is not None:
            stmt = stmt.where(PolicyEvaluationLog.capability_key == capability_key)
        stmt = stmt.order_by(PolicyEvaluationLog.evaluated_at.desc()).limit(limit)
        return list(self.db.execute(stmt).scalars().all())


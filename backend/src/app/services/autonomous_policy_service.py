"""Configurable PolicyRecord resolution & strict validation for Autonomous Execution."""

import uuid
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.exceptions import (
    AutonomousExecutionValidationError,
    InvalidAutonomousPolicyError,
)
from app.models.policy_record import PolicyRecord
from app.schemas.autonomous_execution import (
    AutonomousPolicyEntryOut,
    ComplaintsPolicy,
    OverdueTasksPolicy,
    PurchasingPolicy,
    ReplenishmentPolicy,
    TransferPolicy,
    WorkerPolicy,
)
from app.services import audit_service

AUTONOMOUS_POLICY_MODELS: dict[str, type[BaseModel]] = {
    "autonomous.replenishment": ReplenishmentPolicy,
    "autonomous.transfer": TransferPolicy,
    "autonomous.purchasing": PurchasingPolicy,
    "autonomous.complaints": ComplaintsPolicy,
    "autonomous.overdue_tasks": OverdueTasksPolicy,
    "autonomous.worker": WorkerPolicy,
}


@dataclass(frozen=True)
class ResolvedAutonomousPolicy:
    """Resolved policy model alongside its precedence source."""

    policy_key: str
    source: Literal["store", "organization", "default"]
    model: BaseModel


class AutonomousPolicyService:
    """Resolves and validates store/org autonomous policies with ADR-036 compliance."""

    def resolve_policy(
        self,
        db: Session,
        *,
        organization_id: uuid.UUID,
        store_id: uuid.UUID,
        policy_key: str,
    ) -> ResolvedAutonomousPolicy:
        """Resolve policy using Store > Organization > Documented Default precedence.

        Never silently substitutes defaults for an explicitly invalid PolicyRecord.
        """
        schema_cls = AUTONOMOUS_POLICY_MODELS.get(policy_key)
        if schema_cls is None:
            raise AutonomousExecutionValidationError(
                f"Unsupported autonomous policy key: {policy_key}"
            )

        store_rec = db.scalar(
            select(PolicyRecord).where(
                PolicyRecord.organization_id == organization_id,
                PolicyRecord.store_id == store_id,
                PolicyRecord.policy_key == policy_key,
            )
        )
        if store_rec is not None:
            return ResolvedAutonomousPolicy(
                policy_key=policy_key,
                source="store",
                model=self._validate_record(policy_key, store_rec.policy_value_json),
            )

        org_rec = db.scalar(
            select(PolicyRecord).where(
                PolicyRecord.organization_id == organization_id,
                PolicyRecord.store_id.is_(None),
                PolicyRecord.policy_key == policy_key,
            )
        )
        if org_rec is not None:
            return ResolvedAutonomousPolicy(
                policy_key=policy_key,
                source="organization",
                model=self._validate_record(policy_key, org_rec.policy_value_json),
            )

        return ResolvedAutonomousPolicy(
            policy_key=policy_key,
            source="default",
            model=schema_cls(),
        )

    def list_effective_policies(
        self,
        db: Session,
        *,
        organization_id: uuid.UUID,
        store_id: uuid.UUID,
    ) -> list[AutonomousPolicyEntryOut]:
        """Return all six autonomous policies with their effective values and sources."""
        entries: list[AutonomousPolicyEntryOut] = []
        for key in AUTONOMOUS_POLICY_MODELS:
            resolved = self.resolve_policy(
                db, organization_id=organization_id, store_id=store_id, policy_key=key
            )
            entries.append(
                AutonomousPolicyEntryOut(
                    policy_key=key,
                    source=resolved.source,
                    value=resolved.model.model_dump(),
                )
            )
        return entries

    def upsert_store_policy(
        self,
        db: Session,
        *,
        organization_id: uuid.UUID,
        store_id: uuid.UUID,
        policy_key: str,
        value: dict[str, Any],
        actor_user_id: uuid.UUID,
        actor_role: str,
    ) -> AutonomousPolicyEntryOut:
        """Validate and upsert a store-scoped autonomous PolicyRecord."""
        if policy_key not in AUTONOMOUS_POLICY_MODELS:
            raise AutonomousExecutionValidationError(
                f"Unsupported autonomous policy key: {policy_key}"
            )
        validated = self._validate_record(policy_key, value)
        existing = db.scalar(
            select(PolicyRecord).where(
                PolicyRecord.organization_id == organization_id,
                PolicyRecord.store_id == store_id,
                PolicyRecord.policy_key == policy_key,
            )
        )
        dumped = validated.model_dump()
        if existing is None:
            rec = PolicyRecord(
                organization_id=organization_id,
                store_id=store_id,
                policy_key=policy_key,
                policy_value_json=dumped,
                updated_by_user_id=actor_user_id,
            )
            db.add(rec)
        else:
            existing.policy_value_json = dumped
            existing.updated_by_user_id = actor_user_id
        db.flush()

        audit_service.record_event(
            db,
            event_type="autonomous.policy_updated",
            outcome="success",
            visibility_scope="store_policy_permitted",
            organization_id=organization_id,
            store_id=store_id,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            target_type="policy_record",
            target_id=policy_key,
            details={"policy_key": policy_key},
        )
        return AutonomousPolicyEntryOut(
            policy_key=policy_key,
            source="store",
            value=dumped,
        )

    @staticmethod
    def _validate_record(policy_key: str, raw_value: dict[str, Any]) -> BaseModel:
        schema_cls = AUTONOMOUS_POLICY_MODELS[policy_key]
        try:
            return schema_cls.model_validate(raw_value)
        except ValidationError as exc:
            raise InvalidAutonomousPolicyError(
                f"Invalid configuration for policy '{policy_key}': {exc.errors()[0]['msg']}",
                details={"policy_key": policy_key},
            ) from exc

"""Configurable PolicyRecord resolution & strict validation for Proactive Monitoring."""

import uuid
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.exceptions import InvalidMonitoringPolicyError, MonitoringValidationError
from app.models.policy_record import PolicyRecord
from app.schemas.monitoring import (
    MonitoringPolicyEntryOut,
    MonitoringPolicyKey,
    PrioritizationPolicy,
    SalesShortfallPolicy,
    ShiftCoveragePolicy,
    StockLevelsPolicy,
    SupplyRiskPolicy,
)

POLICY_KEYS: tuple[MonitoringPolicyKey, ...] = (
    "monitoring.sales_shortfall",
    "monitoring.stock_levels",
    "monitoring.supply_risk",
    "monitoring.shift_coverage",
    "monitoring.prioritization",
)

POLICY_MODELS: dict[str, type[BaseModel]] = {
    "monitoring.sales_shortfall": SalesShortfallPolicy,
    "monitoring.stock_levels": StockLevelsPolicy,
    "monitoring.supply_risk": SupplyRiskPolicy,
    "monitoring.shift_coverage": ShiftCoveragePolicy,
    "monitoring.prioritization": PrioritizationPolicy,
}


@dataclass(frozen=True)
class ResolvedPolicy:
    """Resolved policy object alongside its precedence source."""

    policy_key: str
    source: Literal["store", "organization", "default"]
    model: BaseModel


class MonitoringPolicyService:
    """Resolves and validates store/org monitoring policies with ADR-036 compliance."""

    def resolve_policy(
        self,
        db: Session,
        *,
        organization_id: uuid.UUID,
        store_id: uuid.UUID,
        policy_key: str,
    ) -> ResolvedPolicy:
        """Resolve policy using Store > Organization > Documented Default precedence.

        Raises InvalidMonitoringPolicyError if a persisted PolicyRecord fails validation.
        """
        schema_cls = POLICY_MODELS.get(policy_key)
        if schema_cls is None:
            raise MonitoringValidationError(f"Unsupported monitoring policy key: {policy_key}")

        store_rec = db.scalar(
            select(PolicyRecord).where(
                PolicyRecord.organization_id == organization_id,
                PolicyRecord.store_id == store_id,
                PolicyRecord.policy_key == policy_key,
            )
        )
        if store_rec is not None:
            return ResolvedPolicy(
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
            return ResolvedPolicy(
                policy_key=policy_key,
                source="organization",
                model=self._validate_record(policy_key, org_rec.policy_value_json),
            )

        return ResolvedPolicy(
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
    ) -> list[MonitoringPolicyEntryOut]:
        """Return all five monitoring policies with their effective values and sources."""
        entries: list[MonitoringPolicyEntryOut] = []
        for key in POLICY_KEYS:
            resolved = self.resolve_policy(
                db, organization_id=organization_id, store_id=store_id, policy_key=key
            )
            entries.append(
                MonitoringPolicyEntryOut(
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
        policy_key: MonitoringPolicyKey,
        raw_value: dict[str, Any],
        updated_by_user_id: uuid.UUID,
    ) -> MonitoringPolicyEntryOut:
        """Validate and persist a store-scoped monitoring PolicyRecord."""
        validated = self._validate_record(policy_key, raw_value, for_write=True)
        payload = validated.model_dump()

        existing = db.scalar(
            select(PolicyRecord).where(
                PolicyRecord.organization_id == organization_id,
                PolicyRecord.store_id == store_id,
                PolicyRecord.policy_key == policy_key,
            )
        )
        if existing is None:
            rec = PolicyRecord(
                id=uuid.uuid4(),
                organization_id=organization_id,
                store_id=store_id,
                policy_key=policy_key,
                policy_value_json=payload,
                updated_by_user_id=updated_by_user_id,
            )
            db.add(rec)
        else:
            existing.policy_value_json = payload
            existing.updated_by_user_id = updated_by_user_id
        db.flush()

        return MonitoringPolicyEntryOut(
            policy_key=policy_key,
            source="store",
            value=payload,
        )

    def _validate_record(
        self,
        policy_key: str,
        raw_value: dict[str, Any],
        *,
        for_write: bool = False,
    ) -> BaseModel:
        schema_cls = POLICY_MODELS[policy_key]
        try:
            return schema_cls.model_validate(raw_value)
        except ValidationError as exc:
            if for_write:
                raise MonitoringValidationError(
                    f"Invalid policy configuration for '{policy_key}'.",
                    details=exc.errors(include_url=False, include_context=False),
                ) from exc
            raise InvalidMonitoringPolicyError(
                f"Persisted policy '{policy_key}' is invalid.",
                details=exc.errors(include_url=False, include_context=False),
            ) from exc

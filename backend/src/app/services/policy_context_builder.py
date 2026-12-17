"""PolicyContextBuilder: pre-resolves all DB/clock/financial state before PolicyEngine."""

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.autonomous_execution import AutonomousExecutionState
from app.models.mcp_server import MCPServer
from app.models.mcp_tool import MCPTool
from app.models.monitoring import MonitoringState
from app.repositories.capability_repository import CapabilityRepository
from app.repositories.policy_repository import PolicyRepository
from app.schemas.capability import compute_canonical_arguments_hash
from app.schemas.policy import (
    PolicyActorContext,
    PolicyCapabilitySnapshot,
    PolicyChannel,
    PolicyEnvironmentSnapshot,
    PolicyEvaluationRequest,
    PolicyHealthSnapshot,
    PolicyMCPContextSnapshot,
    PolicyRuleSnapshot,
    PolicyScopeContext,
)
from app.services import simulated_clock_service
from app.services.capability_registry_service import (
    CapabilityNotFoundError,
    CapabilityValidationError,
)
from app.services.financial_resolver import FinancialResolver


class PolicyContextBuilder:
    """Builds an immutable PolicyEvaluationRequest from trusted server-side state."""

    def __init__(self, db: Session) -> None:
        self.db = db
        self.cap_repo = CapabilityRepository(db)
        self.policy_repo = PolicyRepository(db)
        self.financial_resolver = FinancialResolver(db)

    def build_request(
        self,
        *,
        actor: PolicyActorContext,
        scope: PolicyScopeContext,
        channel: PolicyChannel,
        capability_definition_id: uuid.UUID,
        capability_version_id: uuid.UUID | None = None,
        validated_arguments: dict[str, Any] | None = None,
        evaluated_at_utc: datetime | None = None,
    ) -> PolicyEvaluationRequest:
        """Snapshot capability, health, MCP context, clock, pauses, policies, and financials."""
        definition = self.cap_repo.get_definition_by_id(capability_definition_id)
        if definition is None:
            raise CapabilityNotFoundError(
                f"CapabilityDefinition {capability_definition_id} not found."
            )

        target_ver_id = capability_version_id or definition.active_version_id
        version = (
            self.cap_repo.get_version_by_id(target_ver_id)
            if target_ver_id is not None
            else self.cap_repo.get_latest_version(definition.id)
        )
        if version is None or version.capability_definition_id != definition.id:
            raise CapabilityValidationError(
                f"Capability '{definition.capability_key}' has no valid version."
            )

        health = self.cap_repo.get_health(
            definition.id,
            organization_id=definition.organization_id,
            store_id=definition.store_id,
        )
        health_snapshot = (
            PolicyHealthSnapshot(
                health_status=health.health_status,
                consecutive_failures=health.consecutive_failures,
                circuit_open_until=health.circuit_open_until,
            )
            if health is not None
            else PolicyHealthSnapshot()
        )

        mcp_snapshot = PolicyMCPContextSnapshot()
        if definition.capability_source == "mcp" and definition.mcp_tool_id is not None:
            tool = self.db.get(MCPTool, definition.mcp_tool_id)
            if tool is not None:
                server = self.db.get(MCPServer, tool.server_id)
                if server is not None:
                    mcp_snapshot = PolicyMCPContextSnapshot(
                        mcp_server_id=server.id,
                        tenant_context_mode=server.tenant_context_mode,
                    )
                    if not server.is_active or server.health_status == "unreachable":
                        health_snapshot = PolicyHealthSnapshot(
                            health_status="unavailable",
                            consecutive_failures=health_snapshot.consecutive_failures,
                            circuit_open_until=health_snapshot.circuit_open_until,
                        )
                    elif (
                        server.health_status == "degraded"
                        and health_snapshot.health_status == "healthy"
                    ):
                        health_snapshot = PolicyHealthSnapshot(
                            health_status="degraded",
                            consecutive_failures=health_snapshot.consecutive_failures,
                            circuit_open_until=health_snapshot.circuit_open_until,
                        )

        now_utc = evaluated_at_utc or datetime.now(UTC)
        sim_time = now_utc
        store_tz = "UTC"
        is_mon_paused = False
        is_auto_paused = False

        if scope.store_id is not None:
            clock = simulated_clock_service.get_or_create_clock(self.db, scope.store_id)
            sim_time = clock.current_sim_time
            store_tz = clock.timezone
            mon_state = self.db.execute(
                select(MonitoringState).where(MonitoringState.store_id == scope.store_id)
            ).scalar_one_or_none()
            if mon_state is not None and mon_state.status == "paused":
                is_mon_paused = True
            auto_state = self.db.execute(
                select(AutonomousExecutionState).where(
                    AutonomousExecutionState.store_id == scope.store_id
                )
            ).scalar_one_or_none()
            if auto_state is not None and auto_state.status == "paused":
                is_auto_paused = True

        args = dict(validated_arguments or {})
        args_hash = compute_canonical_arguments_hash(args)

        financial_res = self.financial_resolver.resolve(
            capability_key=definition.capability_key,
            department=definition.department,
            rw_classification=version.rw_classification,
            side_effect_class=version.side_effect_class,
            store_id=scope.store_id,
            validated_arguments=args,
            evaluated_at_utc=now_utc,
        )

        policies = self.policy_repo.list_applicable_policies(
            organization_id=scope.organization_id,
            store_id=scope.store_id,
            department=definition.department,
            capability_key=definition.capability_key,
        )
        policy_snapshots = tuple(
            PolicyRuleSnapshot(
                id=p.id,
                organization_id=p.organization_id,
                store_id=p.store_id,
                policy_key=p.policy_key,
                version_number=p.version_number,
                priority=p.priority,
                spec_hash=p.spec_hash,
                rules_json=p.rules_json,
            )
            for p in policies
        )

        return PolicyEvaluationRequest(
            actor=actor,
            scope=scope,
            channel=channel,
            capability=PolicyCapabilitySnapshot(
                capability_definition_id=definition.id,
                capability_version_id=version.id,
                capability_key=definition.capability_key,
                capability_source=definition.capability_source,
                department=definition.department,
                lifecycle_status=definition.lifecycle_status,
                is_enabled=definition.is_enabled,
                version_status=version.version_status,
                spec_hash=version.spec_hash,
                rw_classification=version.rw_classification,
                side_effect_class=version.side_effect_class,
                risk_level=version.risk_level,
                autonomy_eligibility=version.autonomy_eligibility,
                scope_support=version.scope_support,
                idempotency_mode=version.idempotency_mode,
                verification_mode=version.verification_mode,
                required_permissions=version.required_permissions_json,
            ),
            health_snapshot=health_snapshot,
            mcp_context_snapshot=mcp_snapshot,
            environment_snapshot=PolicyEnvironmentSnapshot(
                evaluated_at_utc=now_utc,
                simulated_store_time=sim_time,
                store_timezone=store_tz,
                is_monitoring_paused=is_mon_paused,
                is_autonomous_paused=is_auto_paused,
            ),
            financial_resolution=financial_res,
            validated_arguments=args,
            canonical_arguments_hash=args_hash,
            resolved_policies=policy_snapshots,
        )


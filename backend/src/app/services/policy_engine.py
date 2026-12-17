"""Deterministic Policy Engine (Phase 2 Milestone B.3)."""

from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.models.policy import PolicyEvaluationLog
from app.repositories.policy_repository import PolicyRepository
from app.schemas.policy import (
    PolicyDecision,
    PolicyEvaluationLogRead,
    PolicyEvaluationRequest,
    PolicyRuleConfig,
    PolicyRuleSnapshot,
)
from app.services import audit_service

_PROTECTED_H_CAPABILITIES = frozenset(
    {
        "internal.erp.create_purchase_order",
        "internal.wms.transfer_stock",
    }
)


def _extract_quantity(validated_arguments: dict[str, Any]) -> int | None:
    raw = validated_arguments.get("quantity")
    if raw is None:
        return None
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def _within_hours_window(local_hour: int, window: tuple[int, int]) -> bool:
    start_h, end_h = window
    if start_h <= end_h:
        return start_h <= local_hour < end_h
    return local_hour >= start_h or local_hour < end_h


class PolicyEngine:
    """Pure, deterministic policy evaluator and append-only evaluation logger."""

    @staticmethod
    def evaluate(request: PolicyEvaluationRequest) -> PolicyDecision:
        """Evaluate a pre-resolved PolicyEvaluationRequest with zero I/O or LLM calls."""
        cap = request.capability
        env = request.environment_snapshot
        health = request.health_snapshot
        fin_evidence = request.financial_resolution.model_dump(mode="json")

        def _deny(reason_code: str, explanation: str) -> PolicyDecision:
            return PolicyDecision(
                outcome="DENY",
                reason_code=reason_code,
                explanation=explanation,
                matched_policy_ids=(),
                constraints={},
                requires_h_approval=False,
                financial_evidence=fin_evidence,
                capability_spec_hash=cap.spec_hash,
            )

        # 1. Capability lifecycle, publication & health
        if (
            cap.lifecycle_status != "enabled"
            or not cap.is_enabled
            or cap.version_status != "published"
        ):
            return _deny(
                "CAPABILITY_UNAVAILABLE",
                f"Capability '{cap.capability_key}' is not enabled with a published version.",
            )

        eff_health = health.health_status
        if eff_health == "circuit_open" and (
            health.circuit_open_until is None or health.circuit_open_until > env.evaluated_at_utc
        ):
            return _deny(
                "CAPABILITY_UNAVAILABLE",
                f"Capability '{cap.capability_key}' circuit breaker is open.",
            )
        if eff_health == "unavailable":
            return _deny(
                "CAPABILITY_UNAVAILABLE",
                f"Capability '{cap.capability_key}' is unavailable.",
            )

        # 2. Tenant/store scope & MCP context
        if cap.scope_support == "store_required" and request.scope.store_id is None:
            return _deny(
                "SCOPE_OR_CONTEXT_VIOLATION",
                f"Capability '{cap.capability_key}' requires a store_id.",
            )
        if cap.scope_support == "org_only" and request.scope.store_id is not None:
            return _deny(
                "SCOPE_OR_CONTEXT_VIOLATION",
                f"Capability '{cap.capability_key}' is org_only and forbids store_id.",
            )
        arg_store_id = request.validated_arguments.get("store_id")
        if (
            arg_store_id is not None
            and request.scope.store_id is not None
            and str(arg_store_id) != str(request.scope.store_id)
        ):
            return _deny(
                "MCP_CONTEXT_CONFLICT",
                "Argument store_id conflicts with trusted security context store_id.",
            )
        arg_org_id = request.validated_arguments.get("organization_id")
        if arg_org_id is not None and str(arg_org_id) != str(request.scope.organization_id):
            return _deny(
                "SCOPE_OR_CONTEXT_VIOLATION",
                "Argument organization_id conflicts with trusted organization_id.",
            )
        if cap.capability_source == "mcp" and request.mcp_context_snapshot.tenant_context_mode in {
            None,
            "unconfigured",
        }:
            return _deny(
                "MCP_TENANT_CONTEXT_UNCONFIGURED",
                "MCP server tenant_context_mode is unconfigured (fail-closed).",
            )

        # 3. Actor RBAC (capability contract)
        allowed_cap_roles = cap.required_permissions.get("roles", [])
        if request.actor.role not in allowed_cap_roles:
            return _deny(
                "RBAC_FORBIDDEN",
                f"Role '{request.actor.role}' is not permitted for '{cap.capability_key}'.",
            )

        # 4. Parse & validate all resolved policies (fail-closed on invalid JSONB)
        parsed_policies: list[tuple[PolicyRuleSnapshot, PolicyRuleConfig]] = []
        for snap in request.resolved_policies:
            try:
                cfg = PolicyRuleConfig.model_validate(snap.rules_json)
            except ValidationError as exc:
                return _deny(
                    "INVALID_POLICY_CONFIG",
                    f"Policy '{snap.policy_key}' has invalid configuration "
                    f"({exc.error_count()} errors).",
                )
            parsed_policies.append((snap, cfg))

        matched_ids = tuple(snap.id for snap, _ in parsed_policies)

        # Policy-level RBAC check (cannot widen capability roles)
        for snap, cfg in parsed_policies:
            if cfg.allowed_roles is not None and request.actor.role not in cfg.allowed_roles:
                return PolicyDecision(
                    outcome="DENY",
                    reason_code="RBAC_FORBIDDEN",
                    explanation=(
                        f"Role '{request.actor.role}' denied by policy '{snap.policy_key}'."
                    ),
                    matched_policy_ids=matched_ids,
                    financial_evidence=fin_evidence,
                    capability_spec_hash=cap.spec_hash,
                )

        # 5. Pause fences
        if request.channel == "autonomous_worker" and env.is_autonomous_paused:
            return PolicyDecision(
                outcome="DENY",
                reason_code="OPERATIONAL_PAUSED",
                explanation="Autonomous execution is paused for this store.",
                matched_policy_ids=matched_ids,
                financial_evidence=fin_evidence,
                capability_spec_hash=cap.spec_hash,
            )
        if (
            request.channel == "autonomous_worker"
            and cap.rw_classification == "read_only"
            and env.is_monitoring_paused
        ):
            return PolicyDecision(
                outcome="DENY",
                reason_code="OPERATIONAL_PAUSED",
                explanation="Monitoring is paused for this store.",
                matched_policy_ids=matched_ids,
                financial_evidence=fin_evidence,
                capability_spec_hash=cap.spec_hash,
            )

        # 6. Resolve Org vs Store policy parameters & working hours
        org_policies = [(s, c) for s, c in parsed_policies if s.store_id is None]
        store_policies = [(s, c) for s, c in parsed_policies if s.store_id is not None]

        # Explicit DENY effect in any policy
        for snap, cfg in parsed_policies:
            if cfg.effect == "DENY":
                return PolicyDecision(
                    outcome="DENY",
                    reason_code="POLICY_DENIED",
                    explanation=f"Denied by policy '{snap.policy_key}'.",
                    matched_policy_ids=matched_ids,
                    financial_evidence=fin_evidence,
                    capability_spec_hash=cap.spec_hash,
                )

        # Working-hours window check
        effective_hours: tuple[int, int] | None = None
        for _, cfg in org_policies:
            if cfg.allowed_hours_window is not None:
                effective_hours = cfg.allowed_hours_window
                break
        for _, cfg in store_policies:
            if cfg.allowed_hours_window is not None:
                if effective_hours is None:
                    effective_hours = cfg.allowed_hours_window
                else:
                    # Store can tighten window; relaxation requires org allow_store_relaxation
                    s_start, s_end = cfg.allowed_hours_window
                    o_start, o_end = effective_hours
                    if s_start >= o_start and s_end <= o_end:
                        effective_hours = cfg.allowed_hours_window

        if effective_hours is not None:
            try:
                tz = ZoneInfo(env.store_timezone)
            except ZoneInfoNotFoundError:
                return _deny(
                    "INVALID_TIMEZONE",
                    f"Unknown store timezone '{env.store_timezone}'.",
                )
            local_hour = env.simulated_store_time.astimezone(tz).hour
            if not _within_hours_window(local_hour, effective_hours):
                return PolicyDecision(
                    outcome="DENY",
                    reason_code="OUTSIDE_WORKING_HOURS",
                    explanation=(
                        f"Simulated store hour {local_hour:02d}:00 ({env.store_timezone}) "
                        f"is outside allowed window {effective_hours}."
                    ),
                    matched_policy_ids=matched_ids,
                    financial_evidence=fin_evidence,
                    capability_spec_hash=cap.spec_hash,
                )

        # 7. Read-only capability
        if cap.rw_classification == "read_only":
            if eff_health == "degraded":
                return PolicyDecision(
                    outcome="ALLOW_WITH_CONSTRAINTS",
                    reason_code="DEGRADED_HEALTH_CONSTRAINTS",
                    explanation="Read-only capability allowed with degraded-health constraints.",
                    matched_policy_ids=matched_ids,
                    constraints={"allow_retries": False, "require_verification": True},
                    financial_evidence=fin_evidence,
                    capability_spec_hash=cap.spec_hash,
                )
            return PolicyDecision(
                outcome="ALLOW",
                reason_code="POLICY_ALLOWED",
                explanation="Read-only capability authorized.",
                matched_policy_ids=matched_ids,
                financial_evidence=fin_evidence,
                capability_spec_hash=cap.spec_hash,
            )

        # 8. Write capability thresholds & bounded store relaxation
        hard_max_amount: float | None = None
        max_auto_approve_amount: float | None = None
        hard_max_quantity: int | None = None
        max_quantity: int | None = None
        store_relaxation_applied = False
        relaxation_details: dict[str, Any] | None = None

        org_relax_policy: tuple[PolicyRuleSnapshot, PolicyRuleConfig] | None = None
        for snap, cfg in org_policies:
            if cfg.hard_max_amount is not None:
                hard_max_amount = (
                    cfg.hard_max_amount
                    if hard_max_amount is None
                    else min(hard_max_amount, cfg.hard_max_amount)
                )
            if cfg.max_auto_approve_amount is not None:
                max_auto_approve_amount = (
                    cfg.max_auto_approve_amount
                    if max_auto_approve_amount is None
                    else min(max_auto_approve_amount, cfg.max_auto_approve_amount)
                )
            if cfg.hard_max_quantity is not None:
                hard_max_quantity = (
                    cfg.hard_max_quantity
                    if hard_max_quantity is None
                    else min(hard_max_quantity, cfg.hard_max_quantity)
                )
            if cfg.max_quantity is not None:
                max_quantity = (
                    cfg.max_quantity
                    if max_quantity is None
                    else min(max_quantity, cfg.max_quantity)
                )
            if cfg.allow_store_relaxation:
                org_relax_policy = (snap, cfg)

        for snap, cfg in store_policies:
            if cfg.hard_max_amount is not None and (
                hard_max_amount is None or cfg.hard_max_amount <= hard_max_amount
            ):
                hard_max_amount = cfg.hard_max_amount
            if cfg.hard_max_quantity is not None and (
                hard_max_quantity is None or cfg.hard_max_quantity <= hard_max_quantity
            ):
                hard_max_quantity = cfg.hard_max_quantity
            if cfg.max_auto_approve_amount is not None:
                if (
                    max_auto_approve_amount is None
                    or cfg.max_auto_approve_amount <= max_auto_approve_amount
                ):
                    max_auto_approve_amount = cfg.max_auto_approve_amount
                elif org_relax_policy is not None:
                    org_snap, org_cfg = org_relax_policy
                    bounds = org_cfg.relaxation_bounds.get("max_auto_approve_amount")
                    if bounds is not None and bounds[0] <= cfg.max_auto_approve_amount <= bounds[1]:
                        max_auto_approve_amount = cfg.max_auto_approve_amount
                        store_relaxation_applied = True
                        relaxation_details = {
                            "org_policy_id": str(org_snap.id),
                            "store_policy_id": str(snap.id),
                            "field": "max_auto_approve_amount",
                            "value": cfg.max_auto_approve_amount,
                            "justification": cfg.justification,
                        }
            if cfg.max_quantity is not None:
                if max_quantity is None or cfg.max_quantity <= max_quantity:
                    max_quantity = cfg.max_quantity
                elif org_relax_policy is not None:
                    org_snap, org_cfg = org_relax_policy
                    bounds = org_cfg.relaxation_bounds.get("max_quantity")
                    if bounds is not None and bounds[0] <= float(cfg.max_quantity) <= bounds[1]:
                        max_quantity = cfg.max_quantity
                        store_relaxation_applied = True
                        relaxation_details = {
                            "org_policy_id": str(org_snap.id),
                            "store_policy_id": str(snap.id),
                            "field": "max_quantity",
                            "value": cfg.max_quantity,
                            "justification": cfg.justification,
                        }

        resolved_amount = request.financial_resolution.resolved_amount
        qty = _extract_quantity(request.validated_arguments)

        # Hard ceilings -> DENY
        if (
            hard_max_amount is not None
            and resolved_amount is not None
            and resolved_amount > hard_max_amount
        ):
            return PolicyDecision(
                outcome="DENY",
                reason_code="THRESHOLD_EXCEEDED",
                explanation=(
                    f"Resolved amount {resolved_amount} exceeds hard_max_amount {hard_max_amount}."
                ),
                matched_policy_ids=matched_ids,
                financial_evidence=fin_evidence,
                capability_spec_hash=cap.spec_hash,
            )
        if hard_max_quantity is not None and qty is not None and qty > hard_max_quantity:
            return PolicyDecision(
                outcome="DENY",
                reason_code="THRESHOLD_EXCEEDED",
                explanation=f"Quantity {qty} exceeds hard_max_quantity {hard_max_quantity}.",
                matched_policy_ids=matched_ids,
                financial_evidence=fin_evidence,
                capability_spec_hash=cap.spec_hash,
            )

        # 9. Manual-only in autonomous worker -> DENY
        if cap.autonomy_eligibility == "manual_only" and request.channel == "autonomous_worker":
            return PolicyDecision(
                outcome="DENY",
                reason_code="MANUAL_ONLY_IN_WORKER",
                explanation=f"Capability '{cap.capability_key}' is manual_only.",
                matched_policy_ids=matched_ids,
                financial_evidence=fin_evidence,
                capability_spec_hash=cap.spec_hash,
            )

        # 10. H-Approval determination
        requires_h = (
            cap.autonomy_eligibility == "h_approval_required"
            or cap.capability_key in _PROTECTED_H_CAPABILITIES
            or cap.risk_level in {"high", "critical"}
            or cap.side_effect_class == "financial_commitment"
            or (
                cap.capability_source == "mcp"
                and cap.verification_mode == "operator_reconciliation"
            )
            or (
                request.financial_resolution.valuation_basis == "unresolved"
                and (
                    max_auto_approve_amount is not None
                    or cap.department in {"procurement_suppliers", "pricing_promotions"}
                )
            )
            or (
                max_auto_approve_amount is not None
                and resolved_amount is not None
                and resolved_amount > max_auto_approve_amount
            )
            or (max_quantity is not None and qty is not None and qty > max_quantity)
            or any(
                cfg.requires_h_approval is True or cfg.effect == "REQUIRE_APPROVAL"
                for _, cfg in parsed_policies
            )
        )
        if requires_h:
            return PolicyDecision(
                outcome="REQUIRE_APPROVAL",
                reason_code="H_APPROVAL_REQUIRED",
                explanation=f"Formal human approval required for '{cap.capability_key}'.",
                matched_policy_ids=matched_ids,
                constraints={"requires_h_approval": True},
                requires_h_approval=True,
                financial_evidence=fin_evidence,
                capability_spec_hash=cap.spec_hash,
                store_relaxation_applied=store_relaxation_applied,
                relaxation_audit_details=relaxation_details,
            )

        # 11. Interactive Copilot / verification / degraded constraints
        constraints: dict[str, Any] = {}
        for _, cfg in parsed_policies:
            constraints.update(cfg.constraints)
        if request.channel == "copilot":
            constraints["require_chat_confirmation"] = True
        if cap.verification_mode == "db_read_back":
            constraints["require_db_read_back"] = True
        if eff_health == "degraded":
            constraints["allow_retries"] = False
            constraints["require_verification"] = True
        if any(cfg.effect == "ALLOW_WITH_CONSTRAINTS" for _, cfg in parsed_policies):
            constraints.setdefault("policy_constrained", True)

        if constraints:
            return PolicyDecision(
                outcome="ALLOW_WITH_CONSTRAINTS",
                reason_code="ALLOWED_WITH_CONSTRAINTS",
                explanation=f"Capability '{cap.capability_key}' allowed with constraints.",
                matched_policy_ids=matched_ids,
                constraints=constraints,
                financial_evidence=fin_evidence,
                capability_spec_hash=cap.spec_hash,
                store_relaxation_applied=store_relaxation_applied,
                relaxation_audit_details=relaxation_details,
            )

        return PolicyDecision(
            outcome="ALLOW",
            reason_code="POLICY_ALLOWED",
            explanation=f"Capability '{cap.capability_key}' authorized.",
            matched_policy_ids=matched_ids,
            financial_evidence=fin_evidence,
            capability_spec_hash=cap.spec_hash,
            store_relaxation_applied=store_relaxation_applied,
            relaxation_audit_details=relaxation_details,
        )

    @staticmethod
    def evaluate_and_log(
        db: Session,
        request: PolicyEvaluationRequest,
    ) -> tuple[PolicyDecision, PolicyEvaluationLogRead]:
        """Evaluate PolicyEvaluationRequest and append immutable log + audit events."""
        decision = PolicyEngine.evaluate(request)
        repo = PolicyRepository(db)

        log_row = PolicyEvaluationLog(
            organization_id=request.scope.organization_id,
            store_id=request.scope.store_id,
            capability_version_id=request.capability.capability_version_id,
            capability_key=request.capability.capability_key,
            actor_user_id=request.actor.user_id,
            actor_role=request.actor.role,
            channel=request.channel,
            outcome=decision.outcome,
            reason_code=decision.reason_code,
            canonical_arguments_hash=request.canonical_arguments_hash,
            financial_evidence_json=decision.financial_evidence,
            matched_policy_ids_json=[str(pid) for pid in decision.matched_policy_ids],
            constraints_json=decision.constraints,
        )
        repo.create_evaluation_log(log_row)

        if decision.store_relaxation_applied and decision.relaxation_audit_details is not None:
            audit_service.record_event(
                db,
                event_type="policy.store_relaxation.applied",
                outcome="success",
                visibility_scope="admin_only",
                organization_id=request.scope.organization_id,
                store_id=request.scope.store_id,
                actor_user_id=request.actor.user_id,
                actor_role=request.actor.role,
                target_type="policy_evaluation",
                target_id=str(log_row.id),
                details=decision.relaxation_audit_details,
            )

        if decision.outcome == "DENY":
            audit_service.record_event(
                db,
                event_type="policy.denied",
                outcome="denied",
                visibility_scope="admin_only",
                organization_id=request.scope.organization_id,
                store_id=request.scope.store_id,
                actor_user_id=request.actor.user_id,
                actor_role=request.actor.role,
                target_type="capability_definition",
                target_id=str(request.capability.capability_definition_id),
                details={
                    "capability_key": request.capability.capability_key,
                    "reason_code": decision.reason_code,
                    "policy_evaluation_id": str(log_row.id),
                },
            )
        elif decision.outcome == "REQUIRE_APPROVAL":
            audit_service.record_event(
                db,
                event_type="policy.approval_required",
                outcome="success",
                visibility_scope="store_policy_permitted",
                organization_id=request.scope.organization_id,
                store_id=request.scope.store_id,
                actor_user_id=request.actor.user_id,
                actor_role=request.actor.role,
                target_type="capability_definition",
                target_id=str(request.capability.capability_definition_id),
                details={
                    "capability_key": request.capability.capability_key,
                    "reason_code": decision.reason_code,
                    "policy_evaluation_id": str(log_row.id),
                },
            )

        return decision, PolicyEvaluationLogRead.model_validate(log_row)

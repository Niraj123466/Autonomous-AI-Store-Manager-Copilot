"""Pure deterministic unit tests for PolicyEngine.evaluate() (zero DB/LLM/clock)."""

import uuid
from datetime import UTC, datetime, timedelta

from app.schemas.capability import compute_canonical_arguments_hash
from app.schemas.policy import (
    FinancialResolution,
    PolicyActorContext,
    PolicyCapabilitySnapshot,
    PolicyEnvironmentSnapshot,
    PolicyEvaluationRequest,
    PolicyHealthSnapshot,
    PolicyMCPContextSnapshot,
    PolicyRuleSnapshot,
    PolicyScopeContext,
)
from app.services.policy_engine import PolicyEngine

_NOW = datetime(2026, 12, 20, 14, 0, 0, tzinfo=UTC)
_ORG_ID = uuid.uuid4()
_STORE_ID = uuid.uuid4()
_USER_ID = uuid.uuid4()


def _build_request(
    *,
    role: str = "Manager",
    channel: str = "autonomous_worker",
    rw_classification: str = "write",
    side_effect_class: str = "internal_reversible",
    risk_level: str = "low",
    autonomy_eligibility: str = "auto_eligible",
    capability_key: str = "internal.wms.replenish_shelf",
    capability_source: str = "internal",
    verification_mode: str = "none",
    lifecycle_status: str = "enabled",
    is_enabled: bool = True,
    version_status: str = "published",
    health_status: str = "healthy",
    circuit_open_until: datetime | None = None,
    tenant_context_mode: str | None = None,
    is_autonomous_paused: bool = False,
    is_monitoring_paused: bool = False,
    sim_time: datetime = _NOW,
    store_tz: str = "UTC",
    valuation_basis: str = "selling_price",
    resolved_amount: float | None = 50.0,
    args: dict[str, object] | None = None,
    policies: tuple[PolicyRuleSnapshot, ...] = (),
) -> PolicyEvaluationRequest:
    validated_args = dict(args or {"quantity": 10})
    return PolicyEvaluationRequest(
        actor=PolicyActorContext(user_id=_USER_ID, role=role),
        scope=PolicyScopeContext(
            organization_id=_ORG_ID, store_id=_STORE_ID, scope_mode="store"
        ),
        channel=channel,  # type: ignore[arg-type]
        capability=PolicyCapabilitySnapshot(
            capability_definition_id=uuid.uuid4(),
            capability_version_id=uuid.uuid4(),
            capability_key=capability_key,
            capability_source=capability_source,
            department="inventory",
            lifecycle_status=lifecycle_status,
            is_enabled=is_enabled,
            version_status=version_status,
            spec_hash="a" * 64,
            rw_classification=rw_classification,
            side_effect_class=side_effect_class,
            risk_level=risk_level,
            autonomy_eligibility=autonomy_eligibility,
            scope_support="store_required",
            idempotency_mode="required_key",
            verification_mode=verification_mode,
            required_permissions={"roles": ["Administrator", "Manager", "system_worker"]},
        ),
        health_snapshot=PolicyHealthSnapshot(
            health_status=health_status,
            circuit_open_until=circuit_open_until,
        ),
        mcp_context_snapshot=PolicyMCPContextSnapshot(
            tenant_context_mode=tenant_context_mode,
        ),
        environment_snapshot=PolicyEnvironmentSnapshot(
            evaluated_at_utc=_NOW,
            simulated_store_time=sim_time,
            store_timezone=store_tz,
            is_monitoring_paused=is_monitoring_paused,
            is_autonomous_paused=is_autonomous_paused,
        ),
        financial_resolution=FinancialResolution(
            valuation_basis=valuation_basis,  # type: ignore[arg-type]
            resolved_amount=resolved_amount,
            resolved_at=_NOW,
        ),
        validated_arguments=validated_args,
        canonical_arguments_hash=compute_canonical_arguments_hash(validated_args),
        resolved_policies=policies,
    )


def test_all_four_outcomes_and_determinism() -> None:
    # 1. ALLOW (read_only or low-risk autonomous write)
    req_allow = _build_request(rw_classification="read_only", side_effect_class="none")
    d1 = PolicyEngine.evaluate(req_allow)
    d2 = PolicyEngine.evaluate(req_allow)
    assert d1.outcome == "ALLOW"
    assert d1 == d2

    # 2. ALLOW_WITH_CONSTRAINTS (interactive copilot write)
    req_constraints = _build_request(channel="copilot", verification_mode="db_read_back")
    dc = PolicyEngine.evaluate(req_constraints)
    assert dc.outcome == "ALLOW_WITH_CONSTRAINTS"
    assert dc.constraints["require_chat_confirmation"] is True
    assert dc.constraints["require_db_read_back"] is True

    # 3. REQUIRE_APPROVAL (AUT-12)
    req_h = _build_request(
        capability_key="internal.erp.create_purchase_order",
        side_effect_class="financial_commitment",
        risk_level="high",
        autonomy_eligibility="h_approval_required",
    )
    dh = PolicyEngine.evaluate(req_h)
    assert dh.outcome == "REQUIRE_APPROVAL"
    assert dh.requires_h_approval is True

    # 4. DENY (circuit open)
    req_deny = _build_request(
        health_status="circuit_open", circuit_open_until=_NOW + timedelta(seconds=60)
    )
    dd = PolicyEngine.evaluate(req_deny)
    assert dd.outcome == "DENY"
    assert dd.reason_code == "CAPABILITY_UNAVAILABLE"


def test_rbac_mcp_context_and_scope_conflict_denied() -> None:
    # Unauthorized role
    d_rbac = PolicyEngine.evaluate(_build_request(role="Cashier"))
    assert d_rbac.outcome == "DENY"
    assert d_rbac.reason_code == "RBAC_FORBIDDEN"

    # Unconfigured MCP server fails closed
    d_mcp = PolicyEngine.evaluate(
        _build_request(
            capability_source="mcp",
            capability_key="mcp.pos_srv.get_stock",
            tenant_context_mode="unconfigured",
        )
    )
    assert d_mcp.outcome == "DENY"
    assert d_mcp.reason_code == "MCP_TENANT_CONTEXT_UNCONFIGURED"

    # Conflicting store_id in arguments
    d_conflict = PolicyEngine.evaluate(
        _build_request(args={"store_id": str(uuid.uuid4()), "quantity": 5})
    )
    assert d_conflict.outcome == "DENY"
    assert d_conflict.reason_code == "MCP_CONTEXT_CONFLICT"


def test_pause_fence_and_working_hours_with_simulated_time() -> None:
    # Autonomous pause fence
    d_paused = PolicyEngine.evaluate(_build_request(is_autonomous_paused=True))
    assert d_paused.outcome == "DENY"
    assert d_paused.reason_code == "OPERATIONAL_PAUSED"

    # Working hours: 08:00-20:00 America/New_York; _NOW is 14:00 UTC = 09:00 EST (allowed)
    hours_pol = PolicyRuleSnapshot(
        id=uuid.uuid4(),
        organization_id=_ORG_ID,
        store_id=None,
        policy_key="ops.hours",
        version_number=1,
        priority=100,
        spec_hash="h" * 64,
        rules_json={"allowed_hours_window": [8, 20]},
    )
    d_in = PolicyEngine.evaluate(
        _build_request(store_tz="America/New_York", policies=(hours_pol,))
    )
    assert d_in.outcome == "ALLOW"

    # 03:00 UTC = 22:00 EST (outside 08:00-20:00) -> DENY
    night_utc = datetime(2026, 12, 20, 3, 0, 0, tzinfo=UTC)
    d_out = PolicyEngine.evaluate(
        _build_request(
            sim_time=night_utc, store_tz="America/New_York", policies=(hours_pol,)
        )
    )
    assert d_out.outcome == "DENY"
    assert d_out.reason_code == "OUTSIDE_WORKING_HOURS"


def test_financial_quantity_precedence_and_bounded_store_relaxation() -> None:
    org_pol = PolicyRuleSnapshot(
        id=uuid.uuid4(),
        organization_id=_ORG_ID,
        store_id=None,
        policy_key="replenish.limits",
        version_number=1,
        priority=100,
        spec_hash="o" * 64,
        rules_json={
            "max_auto_approve_amount": 500.0,
            "hard_max_amount": 2000.0,
            "max_quantity": 20,
            "hard_max_quantity": 100,
        },
    )
    # Store tries to relax max_quantity to 50 WITHOUT allow_store_relaxation -> ignored!
    store_relax_unauth = PolicyRuleSnapshot(
        id=uuid.uuid4(),
        organization_id=_ORG_ID,
        store_id=_STORE_ID,
        policy_key="replenish.limits",
        version_number=1,
        priority=100,
        spec_hash="s" * 64,
        rules_json={"max_quantity": 50},
    )
    d_no_relax = PolicyEngine.evaluate(
        _build_request(args={"quantity": 30}, policies=(org_pol, store_relax_unauth))
    )
    assert d_no_relax.outcome == "REQUIRE_APPROVAL"
    assert d_no_relax.store_relaxation_applied is False

    # With Admin-authorized allow_store_relaxation + bounds [10, 60] -> 30 is allowed!
    org_pol_relax = PolicyRuleSnapshot(
        id=uuid.uuid4(),
        organization_id=_ORG_ID,
        store_id=None,
        policy_key="replenish.limits",
        version_number=2,
        priority=100,
        spec_hash="r" * 64,
        rules_json={
            "max_quantity": 20,
            "allow_store_relaxation": True,
            "relaxation_bounds": {"max_quantity": [10, 60]},
        },
    )
    store_relax_auth = PolicyRuleSnapshot(
        id=uuid.uuid4(),
        organization_id=_ORG_ID,
        store_id=_STORE_ID,
        policy_key="replenish.limits",
        version_number=1,
        priority=100,
        spec_hash="s2" * 32,
        rules_json={"max_quantity": 50, "justification": "Weekend traffic"},
    )
    d_relaxed = PolicyEngine.evaluate(
        _build_request(args={"quantity": 30}, policies=(org_pol_relax, store_relax_auth))
    )
    assert d_relaxed.outcome == "ALLOW"
    assert d_relaxed.store_relaxation_applied is True
    assert d_relaxed.relaxation_audit_details is not None

    # Hard ceiling exceeded -> DENY
    d_hard = PolicyEngine.evaluate(
        _build_request(resolved_amount=2500.0, policies=(org_pol,))
    )
    assert d_hard.outcome == "DENY"
    assert d_hard.reason_code == "THRESHOLD_EXCEEDED"


def test_invalid_policy_config_fails_closed() -> None:
    bad_pol = PolicyRuleSnapshot(
        id=uuid.uuid4(),
        organization_id=_ORG_ID,
        store_id=None,
        policy_key="bad.policy",
        version_number=1,
        priority=100,
        spec_hash="x" * 64,
        rules_json={"unknown_field": True, "max_quantity": -5},
    )
    d = PolicyEngine.evaluate(_build_request(policies=(bad_pol,)))
    assert d.outcome == "DENY"
    assert d.reason_code == "INVALID_POLICY_CONFIG"


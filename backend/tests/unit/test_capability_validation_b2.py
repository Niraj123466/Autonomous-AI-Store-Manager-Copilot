"""Unit tests for Milestone B.2 source-specific and risk/approval contract validation."""

import uuid

import pytest
from pydantic import ValidationError

from app.schemas.capability import (
    ApprovalRequirementsContract,
    DependenciesContract,
    RequiredPermissionsContract,
    TimeoutRetryPolicyContract,
    UniversalCapabilityContract,
)


def _contract(**overrides: object) -> UniversalCapabilityContract:
    payload: dict[str, object] = {
        "capability_key": "internal.wms.replenish_shelf",
        "name": "Replenish Shelf",
        "description": "Move stock to shelf.",
        "department": "inventory",
        "category": "replenishment",
        "capability_source": "internal",
        "input_schema_json": {"type": "object", "properties": {"sku": {"type": "string"}}},
        "output_schema_json": {"type": "object"},
        "required_permissions": RequiredPermissionsContract(roles=["Administrator", "Manager"]),
        "scope_support": "store_required",
        "rw_classification": "write",
        "side_effect_class": "internal_reversible",
        "idempotency_mode": "required_key",
        "timeout_retry_policy": TimeoutRetryPolicyContract(max_retries=0),
        "verification_mode": "db_read_back",
        "autonomy_eligibility": "auto_eligible",
        "risk_level": "low",
    }
    payload.update(overrides)
    return UniversalCapabilityContract(**payload)  # type: ignore[arg-type]


def test_empty_required_roles_rejected() -> None:
    with pytest.raises(ValidationError, match="at least one role"):
        _contract(required_permissions=RequiredPermissionsContract(roles=[]))


def test_high_risk_write_cannot_be_auto_eligible() -> None:
    with pytest.raises(ValidationError, match="High/critical risk write"):
        _contract(
            risk_level="high", rw_classification="write", autonomy_eligibility="auto_eligible"
        )

    with pytest.raises(ValidationError, match="High/critical risk write"):
        _contract(
            risk_level="critical", rw_classification="write", autonomy_eligibility="confirm_only"
        )


def test_financial_commitment_requires_h_approval_or_manual() -> None:
    with pytest.raises(ValidationError, match="financial_commitment"):
        _contract(
            side_effect_class="financial_commitment",
            risk_level="medium",
            autonomy_eligibility="auto_eligible",
        )


def test_h_approval_required_cannot_use_class_a() -> None:
    with pytest.raises(ValidationError, match="default_class='A'"):
        _contract(
            risk_level="high",
            autonomy_eligibility="h_approval_required",
            approval_requirements=ApprovalRequirementsContract(default_class="A"),
        )


def test_analytics_source_invariants() -> None:
    valid = _contract(
        capability_source="analytics",
        capability_key="analytics.query.execute",
        department="reporting_bi",
        rw_classification="read_only",
        side_effect_class="none",
        risk_level="low",
        verification_mode="none",
        autonomy_eligibility="auto_eligible",
        dependencies_json=DependenciesContract(requires_analytics_pool=True),
        required_permissions=RequiredPermissionsContract(roles=["Administrator", "Manager"]),
    )
    assert valid.capability_source == "analytics"

    with pytest.raises(ValidationError, match="high or critical risk_level"):
        _contract(
            capability_source="analytics",
            capability_key="analytics.query.risky",
            rw_classification="read_only",
            side_effect_class="none",
            risk_level="high",
            verification_mode="none",
            autonomy_eligibility="auto_eligible",
        )

    with pytest.raises(ValidationError, match="verification_mode='none'"):
        _contract(
            capability_source="analytics",
            capability_key="analytics.query.verify",
            rw_classification="read_only",
            side_effect_class="none",
            risk_level="low",
            verification_mode="db_read_back",
            autonomy_eligibility="auto_eligible",
        )

    with pytest.raises(ValidationError, match="system_worker"):
        _contract(
            capability_source="analytics",
            capability_key="analytics.query.worker",
            rw_classification="read_only",
            side_effect_class="none",
            risk_level="low",
            verification_mode="none",
            autonomy_eligibility="auto_eligible",
            required_permissions=RequiredPermissionsContract(roles=["system_worker"]),
        )


def test_mcp_source_invariants() -> None:
    srv_id = uuid.uuid4()
    valid = _contract(
        capability_source="mcp",
        capability_key="mcp.pos_srv.post_sale",
        rw_classification="write",
        side_effect_class="external_mcp",
        idempotency_mode="non_idempotent",
        verification_mode="operator_reconciliation",
        risk_level="high",
        autonomy_eligibility="h_approval_required",
        dependencies_json=DependenciesContract(mcp_server_id=srv_id),
    )
    assert valid.capability_source == "mcp"

    with pytest.raises(ValidationError, match="analytics_readonly pool"):
        _contract(
            capability_source="mcp",
            capability_key="mcp.pos_srv.bad_pool",
            side_effect_class="external_mcp",
            verification_mode="operator_reconciliation",
            dependencies_json=DependenciesContract(
                mcp_server_id=srv_id, requires_analytics_pool=True
            ),
        )

    with pytest.raises(ValidationError, match="verification_mode='none'"):
        _contract(
            capability_source="mcp",
            capability_key="mcp.pos_srv.no_verify",
            rw_classification="write",
            side_effect_class="external_mcp",
            idempotency_mode="non_idempotent",
            verification_mode="none",
            risk_level="high",
            autonomy_eligibility="h_approval_required",
        )


def test_internal_and_platform_source_invariants() -> None:
    for src, key in [
        ("internal", "internal.wms.bad"),
        ("platform", "platform.h_approval.bad"),
    ]:
        with pytest.raises(ValidationError, match="cannot depend on an MCP server"):
            _contract(
                capability_source=src,
                capability_key=key,
                dependencies_json=DependenciesContract(mcp_server_id=uuid.uuid4()),
            )
        with pytest.raises(ValidationError, match="side_effect_class='external_mcp'"):
            _contract(
                capability_source=src,
                capability_key=key,
                side_effect_class="external_mcp",
            )
        with pytest.raises(ValidationError, match="verification_mode='mcp_verification_hook'"):
            _contract(
                capability_source=src,
                capability_key=key,
                verification_mode="mcp_verification_hook",
            )

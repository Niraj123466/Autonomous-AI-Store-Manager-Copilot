"""Unit tests for Milestone 4: Copilot confirm_proposal PolicyEngine & HApproval binding."""

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import MagicMock, patch

import pytest

from app.adapters.exceptions import (
    CopilotConflictError,
    CopilotForbiddenError,
    HApprovalConflictError,
)
from app.core.deps import AuthenticatedContext
from app.schemas.capability import compute_canonical_arguments_hash
from app.schemas.policy import (
    FinancialResolution,
    PolicyActorContext,
    PolicyCapabilitySnapshot,
    PolicyDecision,
    PolicyEnvironmentSnapshot,
    PolicyEvaluationRequest,
    PolicyScopeContext,
)
from app.services.copilot_service import COPILOT_TOOL_CAPABILITY_KEYS, CopilotService
from app.services.h_approval_service import HApprovalService
from app.services.policy_engine import PolicyEngine


def _make_ctx(
    *,
    user_id: uuid.UUID | None = None,
    store_id: uuid.UUID | None = None,
    role: str = "Manager",
) -> AuthenticatedContext:
    return cast(
        AuthenticatedContext,
        SimpleNamespace(
            user_id=user_id or uuid.uuid4(),
            organization_id=uuid.uuid4(),
            store_id=store_id or uuid.uuid4(),
            role=role,
        ),
    )


def _make_proposal(
    ctx: AuthenticatedContext,
    *,
    tool_identifier: str = "sim.aut_22.create_ticket",
    tool_source: str = "simulated_adapter",
    requires_h_approval: bool = False,
    status: str = "pending_confirmation",
    expires_at: datetime | None = None,
    arguments: dict[str, object] | None = None,
    mcp_tool_id: uuid.UUID | None = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid.uuid4(),
        organization_id=ctx.organization_id,
        store_id=ctx.store_id,
        proposed_by_user_id=ctx.user_id,
        tool_source=tool_source,
        tool_identifier=tool_identifier,
        mcp_tool_id=mcp_tool_id,
        validated_arguments_json=arguments or {"title": "Broken fridge", "priority": "high"},
        impact_summary="Create ticket for broken fridge",
        requires_h_approval=requires_h_approval,
        h_approval_request_id=None,
        idempotency_key=f"prop-{uuid.uuid4().hex}",
        status=status,
        decision_reason=None,
        verification_evidence_json=None,
        expires_at=expires_at or (datetime.now(UTC) + timedelta(minutes=15)),
        completed_at=None,
    )


def _make_cap_def(
    *,
    enabled: bool = True,
    lifecycle: str = "enabled",
    version_id: uuid.UUID | None = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid.uuid4(),
        is_enabled=enabled,
        lifecycle_status=lifecycle,
        active_version_id=version_id if version_id is not None else uuid.uuid4(),
    )


def _make_decision(
    outcome: str,
    *,
    constraints: dict[str, object] | None = None,
    requires_h: bool = False,
) -> PolicyDecision:
    return PolicyDecision(
        outcome=cast(Any, outcome),
        reason_code=f"TEST_{outcome}",
        explanation=f"Test outcome {outcome}",
        matched_policy_ids=(),
        constraints=constraints or {},
        requires_h_approval=requires_h,
        financial_evidence={},
        capability_spec_hash="a" * 64,
    )


def _build_service(
    proposal: SimpleNamespace,
) -> tuple[CopilotService, MagicMock, MagicMock, MagicMock]:
    proposal_repo = MagicMock()
    proposal_repo.get_by_id.return_value = proposal
    proposal_repo.atomic_claim_for_execution.return_value = proposal
    proposal_repo.atomic_claim_for_h_approval.return_value = proposal
    executor = MagicMock()
    executor.validate_and_normalize_proposal_args.side_effect = lambda _db, **kw: dict(
        kw["arguments"]
    )
    executor.execute_non_h_action.return_value = {"verified": True, "ticket_id": "t-1"}
    executor.prepare_h_action.return_value = ("purchase_requisition", uuid.uuid4(), "AUT-12")
    h_service = MagicMock()
    h_service.create_approval_request.return_value = SimpleNamespace(id=uuid.uuid4())
    svc = CopilotService(
        proposal_repo=proposal_repo,
        executor=executor,
        h_approval_service=h_service,
        llm_provider=MagicMock(),
    )
    return svc, proposal_repo, executor, h_service


def test_capability_mapping_covers_all_five_copilot_write_tools() -> None:
    assert COPILOT_TOOL_CAPABILITY_KEYS == {
        "sim.aut_11.replenish_shelf": "internal.wms.replenish_shelf",
        "sim.aut_12.create_requisition": "internal.erp.create_purchase_order",
        "sim.aut_13.create_transfer_request": "internal.wms.transfer_stock",
        "sim.aut_22.create_ticket": "internal.task_desk.create_ticket",
        "sim.aut_30.escalate_task": "internal.task_desk.escalate_task",
    }


def test_deny_blocks_execution_and_audits_policy_evaluation() -> None:
    ctx = _make_ctx()
    proposal = _make_proposal(ctx)
    svc, _, executor, h_service = _build_service(proposal)
    cap_def = _make_cap_def()
    eval_id = uuid.uuid4()
    db = MagicMock()

    with (
        patch.object(
            CopilotService,
            "_resolve_proposal_capability",
            return_value=(cap_def, cap_def.active_version_id),
        ),
        patch("app.services.copilot_service.PolicyContextBuilder") as builder_cls,
        patch(
            "app.services.copilot_service.PolicyEngine.evaluate_and_log",
            return_value=(_make_decision("DENY"), SimpleNamespace(id=eval_id)),
        ),
        patch("app.services.copilot_service.audit_service.record_event") as audit_fn,
    ):
        builder_cls.return_value.build_request.return_value = MagicMock()
        result = svc.confirm_proposal(db, ctx, proposal.id)

    assert result.status == "blocked"
    executor.execute_non_h_action.assert_not_called()
    h_service.create_approval_request.assert_not_called()
    details = audit_fn.call_args.kwargs["details"]
    assert details["policy_evaluation_id"] == str(eval_id)
    assert details["policy_outcome"] == "DENY"


def test_require_approval_binds_all_four_fields_on_h_approval_request() -> None:
    ctx = _make_ctx()
    args: dict[str, object] = {
        "sku_id": str(uuid.uuid4()),
        "supplier_id": str(uuid.uuid4()),
        "requested_quantity": 25,
    }
    proposal = _make_proposal(
        ctx,
        tool_identifier="sim.aut_12.create_requisition",
        requires_h_approval=True,
        arguments=args,
    )
    svc, _, executor, h_service = _build_service(proposal)
    cap_def = _make_cap_def()
    eval_id = uuid.uuid4()
    db = MagicMock()

    with (
        patch.object(
            CopilotService,
            "_resolve_proposal_capability",
            return_value=(cap_def, cap_def.active_version_id),
        ),
        patch("app.services.copilot_service.PolicyContextBuilder") as builder_cls,
        patch(
            "app.services.copilot_service.PolicyEngine.evaluate_and_log",
            return_value=(
                _make_decision("REQUIRE_APPROVAL", requires_h=True),
                SimpleNamespace(id=eval_id),
            ),
        ),
        patch("app.services.copilot_service.audit_service.record_event"),
    ):
        builder_cls.return_value.build_request.return_value = MagicMock()
        result = svc.confirm_proposal(db, ctx, proposal.id)

    assert result.h_approval_request_id is not None
    executor.prepare_h_action.assert_called_once()
    executor.execute_non_h_action.assert_not_called()
    kw = h_service.create_approval_request.call_args.kwargs
    assert kw["capability_definition_id"] == cap_def.id
    assert kw["capability_version_id"] == cap_def.active_version_id
    assert kw["canonical_arguments_hash"] == compute_canonical_arguments_hash(args)
    assert kw["policy_evaluation_id"] == eval_id


def test_allow_executes_non_h_action_and_records_policy_metadata() -> None:
    ctx = _make_ctx()
    proposal = _make_proposal(ctx)
    svc, _, executor, _ = _build_service(proposal)
    cap_def = _make_cap_def()
    eval_id = uuid.uuid4()
    db = MagicMock()

    with (
        patch.object(
            CopilotService,
            "_resolve_proposal_capability",
            return_value=(cap_def, cap_def.active_version_id),
        ),
        patch.object(CopilotService, "_restore_security_context"),
        patch("app.services.copilot_service.PolicyContextBuilder") as builder_cls,
        patch(
            "app.services.copilot_service.PolicyEngine.evaluate_and_log",
            return_value=(_make_decision("ALLOW"), SimpleNamespace(id=eval_id)),
        ),
        patch("app.services.copilot_service.audit_service.record_event"),
    ):
        builder_cls.return_value.build_request.return_value = MagicMock()
        result = svc.confirm_proposal(db, ctx, proposal.id)

    assert result.status == "completed"
    executor.execute_non_h_action.assert_called_once()
    assert result.verification_evidence_json is not None
    assert result.verification_evidence_json["policy_evaluation_id"] == str(eval_id)
    assert result.verification_evidence_json["policy_outcome"] == "ALLOW"


def test_allow_with_constraints_fails_closed_when_read_back_unverified() -> None:
    ctx = _make_ctx()
    proposal = _make_proposal(ctx)
    svc, _, executor, _ = _build_service(proposal)
    executor.execute_non_h_action.return_value = {"verified": False}
    cap_def = _make_cap_def()
    eval_id = uuid.uuid4()
    db = MagicMock()
    constraints: dict[str, object] = {
        "require_chat_confirmation": True,
        "require_db_read_back": True,
    }

    with (
        patch.object(
            CopilotService,
            "_resolve_proposal_capability",
            return_value=(cap_def, cap_def.active_version_id),
        ),
        patch.object(CopilotService, "_restore_security_context"),
        patch("app.services.copilot_service.PolicyContextBuilder") as builder_cls,
        patch(
            "app.services.copilot_service.PolicyEngine.evaluate_and_log",
            return_value=(
                _make_decision("ALLOW_WITH_CONSTRAINTS", constraints=constraints),
                SimpleNamespace(id=eval_id),
            ),
        ),
        patch("app.services.copilot_service.audit_service.record_event"),
    ):
        builder_cls.return_value.build_request.return_value = MagicMock()
        result = svc.confirm_proposal(db, ctx, proposal.id)

    assert result.status == "failed"
    assert "verification" in (result.decision_reason or "").lower()


def test_missing_or_disabled_capability_fails_closed() -> None:
    ctx = _make_ctx()
    proposal_unmapped = _make_proposal(ctx, tool_identifier="sim.unknown.write")
    svc_u, _, exec_u, _ = _build_service(proposal_unmapped)
    db = MagicMock()

    with patch("app.services.copilot_service.audit_service.record_event"):
        res_u = svc_u.confirm_proposal(db, ctx, proposal_unmapped.id)
    assert res_u.status == "blocked"
    exec_u.execute_non_h_action.assert_not_called()

    proposal_dis = _make_proposal(ctx, tool_identifier="sim.aut_22.create_ticket")
    svc_d, _, exec_d, _ = _build_service(proposal_dis)
    disabled_cap = _make_cap_def(enabled=False, lifecycle="disabled")
    with (
        patch("app.services.copilot_service.CapabilityRepository") as repo_cls,
        patch("app.services.copilot_service.audit_service.record_event"),
    ):
        repo_cls.return_value.get_global_definition_by_key.return_value = disabled_cap
        res_d = svc_d.confirm_proposal(db, ctx, proposal_dis.id)
    assert res_d.status == "blocked"
    exec_d.execute_non_h_action.assert_not_called()


def test_retry_expired_and_unauthorized_proposals() -> None:
    ctx = _make_ctx()
    # Idempotent retry on completed proposal
    done = _make_proposal(ctx, status="completed")
    svc_done, _, exec_done, _ = _build_service(done)
    assert svc_done.confirm_proposal(MagicMock(), ctx, done.id).status == "completed"
    exec_done.execute_non_h_action.assert_not_called()

    # Expired proposal
    expired = _make_proposal(ctx, expires_at=datetime.now(UTC) - timedelta(minutes=1))
    svc_exp, repo_exp, exec_exp, _ = _build_service(expired)
    with pytest.raises(CopilotConflictError):
        svc_exp.confirm_proposal(MagicMock(), ctx, expired.id)
    repo_exp.mark_expired_if_past.assert_called_once()
    exec_exp.execute_non_h_action.assert_not_called()

    # Unauthorized non-initiator
    other_ctx = _make_ctx(store_id=ctx.store_id)
    prop = _make_proposal(ctx)
    svc_auth, _, _, _ = _build_service(prop)
    with (
        patch("app.services.copilot_service.audit_service.record_event"),
        pytest.raises(CopilotForbiddenError),
    ):
        svc_auth.confirm_proposal(MagicMock(), other_ctx, prop.id)


def test_h_approval_invalidates_tampered_arguments_and_policy_denial() -> None:
    ctx = _make_ctx()
    cap_id = uuid.uuid4()
    ver_id = uuid.uuid4()
    original_args: dict[str, object] = {"sku_id": str(uuid.uuid4()), "requested_quantity": 10}
    tampered_args: dict[str, object] = {
        "sku_id": original_args["sku_id"],
        "requested_quantity": 999,
    }
    approval = SimpleNamespace(
        id=uuid.uuid4(),
        organization_id=ctx.organization_id,
        store_id=ctx.store_id,
        source_channel="copilot_chat",
        capability_definition_id=cap_id,
        capability_version_id=ver_id,
        canonical_arguments_hash=compute_canonical_arguments_hash(original_args),
        payload_json=tampered_args,
        approval_status="pending",
        updated_at=None,
    )
    h_svc = HApprovalService()
    with (
        patch.object(HApprovalService, "_invalidate_approval") as inv_fn,
        pytest.raises(HApprovalConflictError),
    ):
        h_svc._verify_binding_and_reevaluate(MagicMock(), ctx, approval)  # type: ignore[arg-type]
    inv_fn.assert_called_once()
    assert inv_fn.call_args.kwargs["reason"] == "canonical_arguments_hash_mismatch"

    # Untampered args -> approval-time PolicyEngine re-evaluation DENY invalidates approval
    approval.payload_json = original_args

    class _FakeRegistry:
        def __init__(self, _db: object) -> None:
            pass

        def assert_executable(self, *_args: object, **_kwargs: object) -> tuple[object, None]:
            return SimpleNamespace(active_version_id=ver_id), None

    with (
        patch("app.services.h_approval_service.CapabilityRegistryService", _FakeRegistry),
        patch("app.services.h_approval_service.PolicyContextBuilder") as builder_cls,
        patch(
            "app.services.h_approval_service.PolicyEngine.evaluate_and_log",
            return_value=(_make_decision("DENY"), SimpleNamespace(id=uuid.uuid4())),
        ),
        patch.object(HApprovalService, "_invalidate_approval") as inv_fn2,
        pytest.raises(CopilotForbiddenError),
    ):
        builder_cls.return_value.build_request.return_value = MagicMock()
        h_svc._verify_binding_and_reevaluate(MagicMock(), ctx, approval)  # type: ignore[arg-type]
    inv_fn2.assert_called_once()


@pytest.mark.parametrize(
    ("cap_key", "autonomy", "risk", "side_effect", "expected_outcome"),
    [
        (
            "internal.erp.create_purchase_order",
            "h_approval_required",
            "high",
            "financial_commitment",
            "REQUIRE_APPROVAL",
        ),
        (
            "internal.wms.transfer_stock",
            "h_approval_required",
            "high",
            "internal_reversible",
            "REQUIRE_APPROVAL",
        ),
        (
            "internal.wms.replenish_shelf",
            "auto_eligible",
            "low",
            "internal_reversible",
            "ALLOW_WITH_CONSTRAINTS",
        ),
        (
            "internal.task_desk.create_ticket",
            "auto_eligible",
            "low",
            "internal_reversible",
            "ALLOW_WITH_CONSTRAINTS",
        ),
        (
            "internal.task_desk.escalate_task",
            "auto_eligible",
            "low",
            "notification",
            "ALLOW_WITH_CONSTRAINTS",
        ),
    ],
)
def test_empty_policy_definitions_retains_baseline_contract_enforcement(
    cap_key: str,
    autonomy: str,
    risk: str,
    side_effect: str,
    expected_outcome: str,
) -> None:
    now = datetime.now(UTC)
    req = PolicyEvaluationRequest(
        actor=PolicyActorContext(user_id=uuid.uuid4(), role="Manager"),
        scope=PolicyScopeContext(
            organization_id=uuid.uuid4(), store_id=uuid.uuid4(), scope_mode="store"
        ),
        channel="copilot",
        capability=PolicyCapabilitySnapshot(
            capability_definition_id=uuid.uuid4(),
            capability_version_id=uuid.uuid4(),
            capability_key=cap_key,
            capability_source="internal",
            department="store_operations",
            lifecycle_status="enabled",
            is_enabled=True,
            version_status="published",
            spec_hash="a" * 64,
            rw_classification="write",
            side_effect_class=side_effect,
            risk_level=risk,
            autonomy_eligibility=autonomy,
            scope_support="store_required",
            idempotency_mode="required_key",
            verification_mode="db_read_back",
            required_permissions={"roles": ["Administrator", "Manager"]},
        ),
        environment_snapshot=PolicyEnvironmentSnapshot(
            evaluated_at_utc=now, simulated_store_time=now
        ),
        financial_resolution=FinancialResolution(resolved_at=now),
        validated_arguments={"quantity": 5},
        canonical_arguments_hash="b" * 64,
        resolved_policies=(),
    )
    decision = PolicyEngine.evaluate(req)
    assert decision.outcome == expected_outcome
    if expected_outcome == "ALLOW_WITH_CONSTRAINTS":
        assert decision.constraints.get("require_chat_confirmation") is True
        assert decision.constraints.get("require_db_read_back") is True


def test_capability_version_change_invalidates_stale_approval() -> None:
    ctx = _make_ctx()
    cap_id = uuid.uuid4()
    bound_ver_id = uuid.uuid4()
    new_active_ver_id = uuid.uuid4()
    args: dict[str, object] = {"sku_id": str(uuid.uuid4()), "requested_quantity": 5}
    approval = SimpleNamespace(
        id=uuid.uuid4(),
        organization_id=ctx.organization_id,
        store_id=ctx.store_id,
        source_channel="copilot_chat",
        capability_definition_id=cap_id,
        capability_version_id=bound_ver_id,
        canonical_arguments_hash=compute_canonical_arguments_hash(args),
        payload_json=args,
        approval_status="pending",
        updated_at=None,
    )

    class _FakeRegistry:
        def __init__(self, _db: object) -> None:
            pass

        def assert_executable(self, *_args: object, **_kwargs: object) -> tuple[object, None]:
            return SimpleNamespace(active_version_id=new_active_ver_id), None

    h_svc = HApprovalService()
    with (
        patch("app.services.h_approval_service.CapabilityRegistryService", _FakeRegistry),
        patch.object(HApprovalService, "_invalidate_approval") as inv_fn,
        pytest.raises(HApprovalConflictError),
    ):
        h_svc._verify_binding_and_reevaluate(MagicMock(), ctx, approval)  # type: ignore[arg-type]

    inv_fn.assert_called_once()
    assert inv_fn.call_args.kwargs["reason"] == "capability_version_changed"


def test_scope_change_blocks_cross_store_confirmation_before_policy_or_exec() -> None:
    orig_ctx = _make_ctx()
    other_store_ctx = _make_ctx(user_id=orig_ctx.user_id, store_id=uuid.uuid4())
    proposal = _make_proposal(orig_ctx)
    svc, _, executor, h_service = _build_service(proposal)

    with (
        patch("app.services.copilot_service.PolicyEngine.evaluate_and_log") as eval_fn,
        patch("app.services.copilot_service.audit_service.record_event"),
        pytest.raises(CopilotForbiddenError),
    ):
        svc.confirm_proposal(MagicMock(), other_store_ctx, proposal.id)

    eval_fn.assert_not_called()
    executor.execute_non_h_action.assert_not_called()
    h_service.create_approval_request.assert_not_called()


def test_legacy_requires_h_approval_cannot_be_downgraded_by_allow_policy() -> None:
    ctx = _make_ctx()
    args: dict[str, object] = {
        "sku_id": str(uuid.uuid4()),
        "supplier_id": str(uuid.uuid4()),
        "requested_quantity": 10,
    }
    proposal = _make_proposal(
        ctx,
        tool_identifier="sim.aut_12.create_requisition",
        requires_h_approval=True,
        arguments=args,
    )
    svc, _, executor, h_service = _build_service(proposal)
    cap_def = _make_cap_def()
    eval_id = uuid.uuid4()
    db = MagicMock()

    with (
        patch.object(
            CopilotService,
            "_resolve_proposal_capability",
            return_value=(cap_def, cap_def.active_version_id),
        ),
        patch("app.services.copilot_service.PolicyContextBuilder") as builder_cls,
        patch(
            "app.services.copilot_service.PolicyEngine.evaluate_and_log",
            return_value=(_make_decision("ALLOW"), SimpleNamespace(id=eval_id)),
        ),
        patch("app.services.copilot_service.audit_service.record_event"),
    ):
        builder_cls.return_value.build_request.return_value = MagicMock()
        result = svc.confirm_proposal(db, ctx, proposal.id)

    assert result.requires_h_approval is True
    assert result.h_approval_request_id is not None
    executor.execute_non_h_action.assert_not_called()
    executor.prepare_h_action.assert_called_once()
    kw = h_service.create_approval_request.call_args.kwargs
    assert kw["capability_definition_id"] == cap_def.id
    assert kw["capability_version_id"] == cap_def.active_version_id
    assert kw["canonical_arguments_hash"] == compute_canonical_arguments_hash(args)
    assert kw["policy_evaluation_id"] == eval_id


def test_execution_exception_rolls_back_and_marks_reconciliation_required() -> None:
    ctx = _make_ctx()
    proposal = _make_proposal(ctx)
    svc, _, executor, _ = _build_service(proposal)
    executor.execute_non_h_action.side_effect = RuntimeError("simulated transient crash")
    cap_def = _make_cap_def()
    eval_id = uuid.uuid4()
    db = MagicMock()

    with (
        patch.object(
            CopilotService,
            "_resolve_proposal_capability",
            return_value=(cap_def, cap_def.active_version_id),
        ),
        patch.object(CopilotService, "_restore_security_context") as restore_fn,
        patch("app.services.copilot_service.PolicyContextBuilder") as builder_cls,
        patch(
            "app.services.copilot_service.PolicyEngine.evaluate_and_log",
            return_value=(_make_decision("ALLOW"), SimpleNamespace(id=eval_id)),
        ),
        patch("app.services.copilot_service.audit_service.record_event"),
    ):
        builder_cls.return_value.build_request.return_value = MagicMock()
        result = svc.confirm_proposal(db, ctx, proposal.id)

    assert result.status == "reconciliation_required"
    db.rollback.assert_called_once()
    restore_fn.assert_called()
    assert db.commit.call_count >= 2

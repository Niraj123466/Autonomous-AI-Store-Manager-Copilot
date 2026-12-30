"""Unit tests for SafeExpressionEvaluator and WorkflowValidator (Phase 3 C.3)."""

import uuid
from unittest.mock import MagicMock

import pytest

from app.schemas.capability import CapabilityVersionRead
from app.services.workflow_expression import (
    SafeExpressionError,
    evaluate_expression,
    resolve_input_mapping,
    validate_expression,
)
from app.services.workflow_validator import WorkflowValidator


def test_safe_expression_evaluator_valid_cases() -> None:
    ctx = {
        "input": {"qty": 10, "dept": "dairy"},
        "steps": {"scan": {"output": {"items": [{"sku_id": "abc"}], "count": 3}}},
        "context": {"store_id": "s1"},
    }
    assert evaluate_expression("input['qty'] >= 5 and input['dept'] == 'dairy'", ctx) is True
    assert (
        evaluate_expression("not (input['qty'] < 5) or steps['scan']['output']['count'] == 0", ctx)
        is True
    )
    assert evaluate_expression("steps['scan']['output']['count'] * 2 + 1 == 7", ctx) is True
    assert evaluate_expression("input['dept'] in ['dairy', 'bakery']", ctx) is True

    json_cond = {
        "all": [
            {"path": "$.steps.scan.output.items.length", "op": "gt", "value": 0},
            {"path": "$.input.dept", "op": "eq", "value": "dairy"},
        ]
    }
    assert evaluate_expression(json_cond, ctx) is True

    resolved = resolve_input_mapping(
        {"sku_id": "$.steps.scan.output.items[0].sku_id", "qty": "$.input.qty", "fixed": "ok"},
        ctx,
    )
    assert resolved == {"sku_id": "abc", "qty": 10, "fixed": "ok"}


@pytest.mark.parametrize(
    "bad_expr",
    [
        "len(input)",
        "__import__('os').system('ls')",
        "input.qty",
        "steps['scan'].output",
        "other_var == 1",
        "[x for x in input]",
        "lambda x: x",
        "input['__class__']",
        "10 / 0",
        "f'{input}'",
        "",
    ],
)
def test_safe_expression_evaluator_rejects_unsafe_expressions(bad_expr: str) -> None:
    ctx = {"input": {"qty": 10}, "steps": {}, "context": {}}
    with pytest.raises(SafeExpressionError):
        evaluate_expression(bad_expr, ctx)


def test_safe_expression_evaluator_complexity_limit() -> None:
    expr = " + ".join(["1"] * 40)
    with pytest.raises(SafeExpressionError):
        validate_expression(expr, max_nodes=20)


def _mock_validator_with_cap(cap_key: str = "internal.wms.list_inventory") -> WorkflowValidator:
    db = MagicMock()
    validator = WorkflowValidator(db)
    cap_def = MagicMock()
    cap_def.id = uuid.uuid4()
    cap_def.capability_source = "internal"
    cap_def.capability_key = cap_key
    cap_def.lifecycle_status = "enabled"
    cap_def.is_enabled = True
    cap_def.active_version_id = uuid.uuid4()

    cap_ver = MagicMock(spec=CapabilityVersionRead)
    cap_ver.id = cap_def.active_version_id
    cap_ver.version_status = "published"
    cap_ver.input_schema_json = {
        "type": "object",
        "required": ["sku_id"],
        "properties": {"sku_id": {"type": "string"}, "low_stock_only": {"type": "boolean"}},
        "additionalProperties": False,
    }

    validator._registry = MagicMock()
    validator._registry.repo.get_definition_by_scope_key.return_value = None
    validator._registry.repo.get_global_definition_by_key.side_effect = (
        lambda k: cap_def if k == cap_key else None
    )
    validator._registry.repo.get_version_by_id.return_value = cap_ver
    return validator


def test_workflow_validator_dag_and_schema_checks() -> None:
    validator = _mock_validator_with_cap()
    org_id = uuid.uuid4()
    store_id = uuid.uuid4()

    valid_steps = [
        {
            "step_key": "s1",
            "step_type": "capability",
            "capability_key": "internal.wms.list_inventory",
            "depends_on": [],
            "input_mapping": {"sku_id": "$.input.sku_id"},
        },
        {
            "step_key": "s2",
            "step_type": "condition",
            "depends_on": ["s1"],
            "condition": "steps['s1']['output']['count'] > 0",
        },
    ]
    res = validator.validate(valid_steps, organization_id=org_id, store_id=store_id)
    assert res.is_valid is True
    assert res.topological_order == ["s1", "s2"]
    assert res.max_depth == 2

    # Cycle detection
    cyclic = [
        {"step_key": "a", "step_type": "condition", "depends_on": ["b"], "condition": "1 == 1"},
        {"step_key": "b", "step_type": "condition", "depends_on": ["a"], "condition": "1 == 1"},
    ]
    res_cyc = validator.validate(cyclic, organization_id=org_id, store_id=store_id)
    assert res_cyc.is_valid is False
    assert any("cycle" in e.lower() for e in res_cyc.errors)

    # Self-dependency & unknown dependency
    bad_deps = [
        {
            "step_key": "a",
            "step_type": "condition",
            "depends_on": ["a", "missing"],
            "condition": "1 == 1",
        }
    ]
    res_bad = validator.validate(bad_deps, organization_id=org_id, store_id=store_id)
    assert res_bad.is_valid is False
    assert len(res_bad.errors) >= 2

    # Non-ancestor reference & missing required capability field
    bad_map = [
        {
            "step_key": "s1",
            "step_type": "capability",
            "capability_key": "internal.wms.list_inventory",
            "depends_on": [],
            "input_mapping": {"sku_id": "$.steps.s2.output.id"},
        },
        {"step_key": "s2", "step_type": "condition", "depends_on": [], "condition": "1 == 1"},
    ]
    res_map = validator.validate(bad_map, organization_id=org_id, store_id=store_id)
    assert res_map.is_valid is False
    assert any("upstream dependency" in e for e in res_map.errors)


def test_executable_capability_allowlist_and_validator_rejection() -> None:
    """Only implemented internal handlers are executable; unimplemented ones are rejected."""
    from types import SimpleNamespace

    from app.services.capability_registry_service import (
        IMPLEMENTED_INTERNAL_CAPABILITY_KEYS,
        is_capability_executable,
    )

    assert len(IMPLEMENTED_INTERNAL_CAPABILITY_KEYS) == 5
    for key in (
        "internal.wms.list_inventory",
        "internal.wms.replenish_shelf",
        "internal.task_desk.create_ticket",
        "internal.pos.get_daily_summary",
        "internal.erp.create_purchase_order",
    ):
        assert is_capability_executable("internal", key) is True

    for key in (
        "internal.erp.list_purchase_orders",
        "internal.hr.get_coverage_report",
        "internal.monitoring.rank_unresolved_issues",
        "internal.wms.transfer_stock",
        "internal.task_desk.escalate_task",
        "platform.h_approval.request",
    ):
        assert is_capability_executable("internal", key) is False

    # External MCP tools are dispatched dynamically by transport
    assert is_capability_executable("mcp", "mcp.vendor.get_status") is True

    # Analytics, platform, and unknown sources are excluded from ordinary workflow steps
    assert is_capability_executable("analytics", "analytics.query.execute") is False
    assert is_capability_executable("platform", "platform.h_approval.request") is False
    assert is_capability_executable("unknown", "custom.foo") is False

    # WorkflowValidator rejects registered internal capability with no handler
    fake_def = SimpleNamespace(
        id=uuid.uuid4(),
        capability_source="internal",
        capability_key="internal.wms.transfer_stock",
        lifecycle_status="enabled",
        is_enabled=True,
        active_version_id=uuid.uuid4(),
    )
    fake_ver = SimpleNamespace(
        id=fake_def.active_version_id,
        version_status="published",
        input_schema_json={"type": "object", "properties": {}},
    )

    class _FakeRepo:
        def get_definition_by_scope_key(self, **_kwargs: object) -> object:
            return fake_def

        def get_global_definition_by_key(self, _key: str) -> object:
            return fake_def

        def get_version_by_id(self, _vid: object) -> object:
            return fake_ver

    class _FakeRegistry:
        repo = _FakeRepo()

    validator = WorkflowValidator(db=None)  # type: ignore[arg-type]
    validator._registry = _FakeRegistry()  # type: ignore[assignment]
    res = validator.validate(
        [
            {
                "step_key": "transfer_1",
                "step_type": "capability",
                "capability_key": "internal.wms.transfer_stock",
                "depends_on": [],
                "input_mapping": {},
            }
        ],
        organization_id=uuid.uuid4(),
        store_id=uuid.uuid4(),
    )
    assert res.is_valid is False
    assert any("no implemented execution handler" in e for e in res.errors)


def test_nl_provider_schema_conversion_enforces_strict_limits() -> None:
    """Simplified provider schema still enforces strict server-side limits after parsing."""
    from pydantic import ValidationError

    from app.services.nl_activity_builder_service import (
        NLActivityBuilderError,
        NLActivityBuilderService,
        NLStepDraftProviderSchema,
        NLWorkflowDraftProviderSchema,
    )

    # Valid conversion
    ok = NLWorkflowDraftProviderSchema(
        supported=True,
        workflow_key="stock_check",
        summary="Check stock and open a ticket",
        steps=[
            NLStepDraftProviderSchema(
                step_key="s1",
                step_type="capability",
                capability_key="internal.wms.list_inventory",
                input_mapping_json='{"sku_id": "SKU-001"}',
            )
        ],
    )
    strict = NLActivityBuilderService._convert_provider_draft(ok)
    assert strict.steps[0].input_mapping == {"sku_id": "SKU-001"}

    # Invalid JSON in input_mapping_json rejected
    bad_json = NLWorkflowDraftProviderSchema(
        supported=True,
        workflow_key="bad_json",
        summary="Bad JSON mapping",
        steps=[
            NLStepDraftProviderSchema(
                step_key="s1",
                step_type="capability",
                capability_key="internal.wms.list_inventory",
                input_mapping_json="{not valid json",
            )
        ],
    )
    with pytest.raises(NLActivityBuilderError, match="invalid JSON"):
        NLActivityBuilderService._convert_provider_draft(bad_json)

    # Excessive step count (>50) rejected server-side
    too_many = NLWorkflowDraftProviderSchema(
        supported=True,
        workflow_key="huge",
        summary="Too many steps",
        steps=[
            NLStepDraftProviderSchema(
                step_key=f"s{i}",
                step_type="condition",
                condition="1 == 1",
            )
            for i in range(51)
        ],
    )
    with pytest.raises(ValidationError):
        NLActivityBuilderService._convert_provider_draft(too_many)

    # Oversized summary (>1000) rejected server-side
    long_summary = NLWorkflowDraftProviderSchema(
        supported=True,
        workflow_key="long_sum",
        summary="x" * 1001,
        steps=[],
    )
    with pytest.raises(ValidationError):
        NLActivityBuilderService._convert_provider_draft(long_summary)


def test_python_none_allowed_and_json_null_rejected() -> None:
    """AST evaluator accepts Python None and rejects JSON null as unapproved identifier."""
    expr_ok = "steps['s1']['output']['items'] != None"
    validate_expression(expr_ok)
    ctx_with_item = {"steps": {"s1": {"output": {"items": [1]}}}, "input": {}, "context": {}}
    ctx_with_none = {"steps": {"s1": {"output": {"items": None}}}, "input": {}, "context": {}}
    assert evaluate_expression(expr_ok, ctx_with_item) is True
    assert evaluate_expression(expr_ok, ctx_with_none) is False

    with pytest.raises(SafeExpressionError, match="null"):
        validate_expression("steps['s1']['output']['items'] != null")


def test_entity_resolution_resolves_codes_and_rejects_fabricated_uuids() -> None:
    """Server-side entity resolution replaces valid store codes and rejects fake UUIDs."""
    from app.services.nl_activity_builder_service import NLActivityBuilderService

    store_id = uuid.uuid4()
    real_sku_id = uuid.uuid4()
    real_sup_id = uuid.uuid4()

    class _FakeScalarResult:
        def __init__(self, vals: list[object]) -> None:
            self._vals = vals

        def scalar_one_or_none(self) -> object:
            return self._vals[0] if self._vals else None

        def scalars(self) -> "_FakeScalarResult":
            return self

        def all(self) -> list[object]:
            return self._vals

    call_idx = 0
    responses = [
        [real_sku_id],   # SKU-003 -> resolved
        [real_sup_id],   # SUP-001 -> resolved
        [],              # fake UUID -> rejected
        [],              # unknown code -> rejected
    ]

    class _FakeDB:
        def execute(self, _stmt: object) -> _FakeScalarResult:
            nonlocal call_idx
            res = responses[call_idx]
            call_idx += 1
            return _FakeScalarResult(res)

    svc = NLActivityBuilderService(db=_FakeDB())  # type: ignore[arg-type]
    steps = [
        {
            "step_key": "po_ok",
            "step_type": "capability",
            "capability_key": "internal.erp.create_purchase_order",
            "input_mapping": {"sku_id": "SKU-003", "supplier_id": "SUP-001", "quantity": 10},
        },
        {
            "step_key": "po_fake_uuid",
            "step_type": "capability",
            "capability_key": "internal.erp.create_purchase_order",
            "input_mapping": {
                "sku_id": "00000000-0000-0000-0000-000000000003",
                "supplier_id": "$.steps.s1.output.supplier_id",
            },
        },
        {
            "step_key": "po_missing_code",
            "step_type": "capability",
            "capability_key": "internal.erp.create_purchase_order",
            "input_mapping": {"sku_id": "SKU-999"},
        },
    ]

    errors = svc._resolve_entity_references(steps, store_id=store_id)
    assert steps[0]["input_mapping"]["sku_id"] == str(real_sku_id)
    assert steps[0]["input_mapping"]["supplier_id"] == str(real_sup_id)
    assert steps[1]["input_mapping"]["supplier_id"] == "$.steps.s1.output.supplier_id"
    assert len(errors) == 2
    assert any("unknown or out-of-scope SKU UUID" in e for e in errors)
    assert any("could not resolve SKU code 'SKU-999'" in e for e in errors)


def test_nl_completeness_check_catches_missing_or_unconditional_actions() -> None:
    """Completeness checker flags dead-end conditions and omitted/unconditional explicit actions."""
    from app.services.nl_activity_builder_service import NLActivityBuilderService

    goal = (
        "Check the store inventory, evaluate a condition if any item is low on stock, "
        "and create a task-desk ticket to restock it."
    )
    allowed = {
        "internal.wms.list_inventory",
        "internal.task_desk.create_ticket",
        "internal.erp.create_purchase_order",
    }

    # Complete conditional workflow passes
    complete = [
        {
            "step_key": "s1",
            "step_type": "capability",
            "capability_key": "internal.wms.list_inventory",
            "depends_on": [],
        },
        {
            "step_key": "s2",
            "step_type": "condition",
            "depends_on": ["s1"],
            "condition": "steps['s1']['output']['items'] != None",
        },
        {
            "step_key": "s3",
            "step_type": "capability",
            "capability_key": "internal.task_desk.create_ticket",
            "depends_on": ["s2"],
            "when": "steps['s1']['output']['items'] != None",
        },
    ]
    assert NLActivityBuilderService._check_completeness(goal, complete, allowed) == []

    # Missing ticket & dead-end condition flagged
    incomplete = complete[:2]
    errs = NLActivityBuilderService._check_completeness(goal, incomplete, allowed)
    assert any("dead-end condition" in e for e in errs)
    assert any("internal.task_desk.create_ticket" in e for e in errs)

    # Unconditional ticket (neither depends on condition nor has 'when') flagged
    unconditional = [
        complete[0],
        complete[1],
        {
            "step_key": "s3",
            "step_type": "capability",
            "capability_key": "internal.task_desk.create_ticket",
            "depends_on": ["s1"],
        },
    ]
    errs_uncond = NLActivityBuilderService._check_completeness(goal, unconditional, allowed)
    assert any("must be gated" in e for e in errs_uncond)

    # Missing explicit PO flagged
    po_errs = NLActivityBuilderService._check_completeness(
        "Check stock and create a purchase order for SKU-003.",
        [complete[0]],
        allowed,
    )
    assert any("internal.erp.create_purchase_order" in e for e in po_errs)

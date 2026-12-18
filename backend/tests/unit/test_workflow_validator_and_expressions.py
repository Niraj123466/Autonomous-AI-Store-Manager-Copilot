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

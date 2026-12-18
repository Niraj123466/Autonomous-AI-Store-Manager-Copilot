"""Restricted AST-based safe expression evaluator and path resolver (Phase 3 C.3).

Never uses Python eval() or exec(). Rejects function calls, imports, attribute
access, comprehensions, lambdas, and unapproved data references.
"""

import ast
import operator
import re
from typing import Any

_APPROVED_ROOTS = frozenset({"input", "steps", "context"})
_ALLOWED_JSON_OPS = frozenset(
    {"eq", "neq", "gt", "gte", "lt", "lte", "in", "not_in", "exists", "is_empty"}
)
_PATH_TOKEN_RE = re.compile(r"^([a-zA-Z0-9_-]+)(?:\[(\d+)\])?$")

_BIN_OPS: dict[type[ast.operator], Any] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Mod: operator.mod,
}

_CMP_OPS: dict[type[ast.cmpop], Any] = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
}


class SafeExpressionError(ValueError):
    """Raised when an expression is syntactically invalid, unsafe, or missing required data."""


def _resolve_safe_path(path: str, context: dict[str, Any], *, allow_missing: bool = False) -> Any:
    """Resolve a restricted path like '$.steps.scan.output.items[0].sku_id'."""
    if not isinstance(path, str) or not path.startswith("$."):
        raise SafeExpressionError(f"Path must start with '$.': {path!r}")

    parts = path[2:].split(".")
    if not parts or parts[0] not in _APPROVED_ROOTS:
        raise SafeExpressionError(
            f"Path root must be one of {sorted(_APPROVED_ROOTS)}: {path!r}"
        )

    current: Any = context
    for idx, raw_part in enumerate(parts):
        if raw_part.startswith("__") or raw_part.endswith("__"):
            raise SafeExpressionError(f"Dunder path segment forbidden: {raw_part!r}")

        if raw_part == "length" and idx == len(parts) - 1:
            if isinstance(current, (list, tuple, dict, str)):
                return len(current)
            raise SafeExpressionError(f"Cannot take length of {type(current).__name__}")

        match = _PATH_TOKEN_RE.match(raw_part)
        if match is None:
            raise SafeExpressionError(f"Invalid path segment: {raw_part!r}")

        key, list_idx_str = match.group(1), match.group(2)
        if not isinstance(current, dict) or key not in current:
            if allow_missing:
                return _MISSING
            raise SafeExpressionError(f"Missing field '{key}' in path '{path}'.")
        current = current[key]

        if list_idx_str is not None:
            list_idx = int(list_idx_str)
            if not isinstance(current, (list, tuple)) or list_idx >= len(current):
                if allow_missing:
                    return _MISSING
                raise SafeExpressionError(f"List index [{list_idx}] out of bounds in '{path}'.")
            current = current[list_idx]

    return current


_MISSING = object()


def _validate_ast_node(
    node: ast.AST,
    *,
    depth: int,
    max_depth: int,
    counter: list[int],
    max_nodes: int,
) -> None:
    counter[0] += 1
    if counter[0] > max_nodes:
        raise SafeExpressionError(f"Expression exceeds maximum AST node limit ({max_nodes}).")
    if depth > max_depth:
        raise SafeExpressionError(f"Expression exceeds maximum AST depth ({max_depth}).")

    if isinstance(node, ast.Expression):
        _validate_ast_node(
            node.body, depth=depth + 1, max_depth=max_depth, counter=counter, max_nodes=max_nodes
        )
        return

    if isinstance(node, ast.Constant):
        if not isinstance(node.value, (int, float, str, bool, type(None))):
            raise SafeExpressionError(
                f"Unsupported constant type: {type(node.value).__name__}"
            )
        return

    if isinstance(node, ast.Name):
        if node.id not in _APPROVED_ROOTS:
            raise SafeExpressionError(
                f"Unapproved identifier '{node.id}'; allowed roots: {sorted(_APPROVED_ROOTS)}"
            )
        return

    if isinstance(node, ast.Subscript):
        if not isinstance(node.slice, ast.Constant) or not isinstance(
            node.slice.value, (str, int)
        ):
            raise SafeExpressionError("Subscript key must be a string or integer constant.")
        if isinstance(node.slice.value, str) and (
            node.slice.value.startswith("__") or node.slice.value.endswith("__")
        ):
            raise SafeExpressionError("Dunder subscript keys are forbidden.")
        _validate_ast_node(
            node.value, depth=depth + 1, max_depth=max_depth, counter=counter, max_nodes=max_nodes
        )
        return

    if isinstance(node, (ast.List, ast.Tuple)):
        for elt in node.elts:
            _validate_ast_node(
                elt, depth=depth + 1, max_depth=max_depth, counter=counter, max_nodes=max_nodes
            )
        return

    if isinstance(node, ast.BoolOp):
        if not isinstance(node.op, (ast.And, ast.Or)):
            raise SafeExpressionError(f"Unsupported boolean operator: {type(node.op).__name__}")
        for val in node.values:
            _validate_ast_node(
                val, depth=depth + 1, max_depth=max_depth, counter=counter, max_nodes=max_nodes
            )
        return

    if isinstance(node, ast.UnaryOp):
        if not isinstance(node.op, (ast.Not, ast.UAdd, ast.USub)):
            raise SafeExpressionError(f"Unsupported unary operator: {type(node.op).__name__}")
        _validate_ast_node(
            node.operand,
            depth=depth + 1,
            max_depth=max_depth,
            counter=counter,
            max_nodes=max_nodes,
        )
        return

    if isinstance(node, ast.BinOp):
        if type(node.op) not in _BIN_OPS:
            raise SafeExpressionError(f"Unsupported binary operator: {type(node.op).__name__}")
        _validate_ast_node(
            node.left, depth=depth + 1, max_depth=max_depth, counter=counter, max_nodes=max_nodes
        )
        _validate_ast_node(
            node.right, depth=depth + 1, max_depth=max_depth, counter=counter, max_nodes=max_nodes
        )
        return

    if isinstance(node, ast.Compare):
        for op in node.ops:
            if type(op) not in _CMP_OPS and not isinstance(op, (ast.In, ast.NotIn)):
                raise SafeExpressionError(f"Unsupported comparison operator: {type(op).__name__}")
        _validate_ast_node(
            node.left, depth=depth + 1, max_depth=max_depth, counter=counter, max_nodes=max_nodes
        )
        for comp in node.comparators:
            _validate_ast_node(
                comp, depth=depth + 1, max_depth=max_depth, counter=counter, max_nodes=max_nodes
            )
        return

    # Explicitly rejects Call, Attribute, Import, ImportFrom, Lambda, comprehensions, etc.
    raise SafeExpressionError(f"Forbidden expression construct: {type(node).__name__}")


def _eval_ast_node(node: ast.AST, context: dict[str, Any]) -> Any:
    if isinstance(node, ast.Expression):
        return _eval_ast_node(node.body, context)

    if isinstance(node, ast.Constant):
        return node.value

    if isinstance(node, ast.Name):
        if node.id not in context:
            raise SafeExpressionError(f"Missing context root '{node.id}'.")
        return context[node.id]

    if isinstance(node, ast.Subscript):
        container = _eval_ast_node(node.value, context)
        assert isinstance(node.slice, ast.Constant)
        key = node.slice.value
        if isinstance(container, dict):
            if not isinstance(key, str) or key not in container:
                raise SafeExpressionError(f"Missing key {key!r} in expression lookup.")
            return container[key]
        if isinstance(container, (list, tuple)):
            if (
                not isinstance(key, int)
                or isinstance(key, bool)
                or key < 0
                or key >= len(container)
            ):
                raise SafeExpressionError(f"Invalid list index {key!r} in expression lookup.")
            return container[key]
        raise SafeExpressionError(f"Cannot subscript {type(container).__name__}.")

    if isinstance(node, ast.List):
        return [_eval_ast_node(e, context) for e in node.elts]

    if isinstance(node, ast.Tuple):
        return tuple(_eval_ast_node(e, context) for e in node.elts)

    if isinstance(node, ast.BoolOp):
        if isinstance(node.op, ast.And):
            result: Any = True
            for val in node.values:
                result = _eval_ast_node(val, context)
                if not result:
                    return False
            return bool(result)
        return any(_eval_ast_node(val, context) for val in node.values)

    if isinstance(node, ast.UnaryOp):
        operand = _eval_ast_node(node.operand, context)
        if isinstance(node.op, ast.Not):
            return not bool(operand)
        if not isinstance(operand, (int, float)) or isinstance(operand, bool):
            raise SafeExpressionError("Unary +/- requires a numeric operand.")
        return +operand if isinstance(node.op, ast.UAdd) else -operand

    if isinstance(node, ast.BinOp):
        left = _eval_ast_node(node.left, context)
        right = _eval_ast_node(node.right, context)
        if not isinstance(left, (int, float)) or not isinstance(right, (int, float)):
            raise SafeExpressionError("Arithmetic operators require numeric operands.")
        if isinstance(left, bool) or isinstance(right, bool):
            raise SafeExpressionError("Boolean values cannot be used in arithmetic.")
        if isinstance(node.op, (ast.Div, ast.Mod)) and right == 0:
            raise SafeExpressionError("Division or modulo by zero.")
        return _BIN_OPS[type(node.op)](left, right)

    if isinstance(node, ast.Compare):
        left = _eval_ast_node(node.left, context)
        for op, comp_node in zip(node.ops, node.comparators, strict=True):
            right = _eval_ast_node(comp_node, context)
            if isinstance(op, ast.In):
                ok = left in right if isinstance(right, (list, tuple, str, dict)) else False
            elif isinstance(op, ast.NotIn):
                ok = left not in right if isinstance(right, (list, tuple, str, dict)) else False
            else:
                try:
                    ok = bool(_CMP_OPS[type(op)](left, right))
                except TypeError as exc:
                    raise SafeExpressionError(f"Incompatible comparison types: {exc}") from exc
            if not ok:
                return False
            left = right
        return True

    raise SafeExpressionError(f"Unsupported AST node: {type(node).__name__}")


def _validate_json_condition(
    cond: dict[str, Any], *, depth: int, max_depth: int, counter: list[int], max_nodes: int
) -> None:
    counter[0] += 1
    if counter[0] > max_nodes:
        raise SafeExpressionError(f"Condition exceeds maximum node limit ({max_nodes}).")
    if depth > max_depth:
        raise SafeExpressionError(f"Condition exceeds maximum depth ({max_depth}).")

    if "all" in cond:
        items = cond["all"]
        if not isinstance(items, list) or not items:
            raise SafeExpressionError("'all' must be a non-empty list.")
        for item in items:
            if not isinstance(item, dict):
                raise SafeExpressionError("Each item in 'all' must be a dict.")
            _validate_json_condition(
                item, depth=depth + 1, max_depth=max_depth, counter=counter, max_nodes=max_nodes
            )
        return

    if "any" in cond:
        items = cond["any"]
        if not isinstance(items, list) or not items:
            raise SafeExpressionError("'any' must be a non-empty list.")
        for item in items:
            if not isinstance(item, dict):
                raise SafeExpressionError("Each item in 'any' must be a dict.")
            _validate_json_condition(
                item, depth=depth + 1, max_depth=max_depth, counter=counter, max_nodes=max_nodes
            )
        return

    if "not" in cond:
        inner = cond["not"]
        if not isinstance(inner, dict):
            raise SafeExpressionError("'not' must be a dict.")
        _validate_json_condition(
            inner, depth=depth + 1, max_depth=max_depth, counter=counter, max_nodes=max_nodes
        )
        return

    path = cond.get("path")
    op = cond.get("op")
    if not isinstance(path, str) or not path.startswith("$."):
        raise SafeExpressionError(f"Condition requires valid 'path' starting with '$.': {cond!r}")
    parts = path[2:].split(".")
    if not parts or parts[0] not in _APPROVED_ROOTS:
        raise SafeExpressionError(f"Unapproved path root in condition: {path!r}")
    if op not in _ALLOWED_JSON_OPS:
        raise SafeExpressionError(f"Unsupported condition operator: {op!r}")


def _eval_json_condition(cond: dict[str, Any], context: dict[str, Any]) -> bool:
    if "all" in cond:
        return all(_eval_json_condition(item, context) for item in cond["all"])
    if "any" in cond:
        return any(_eval_json_condition(item, context) for item in cond["any"])
    if "not" in cond:
        return not _eval_json_condition(cond["not"], context)

    path = str(cond["path"])
    op = str(cond["op"])
    if op == "exists":
        val = _resolve_safe_path(path, context, allow_missing=True)
        return val is not _MISSING and val is not None

    left = _resolve_safe_path(path, context, allow_missing=False)
    if op == "is_empty":
        if isinstance(left, (list, tuple, dict, str)):
            return len(left) == 0
        return left is None

    raw_right = cond.get("value")
    right = (
        _resolve_safe_path(raw_right, context, allow_missing=False)
        if isinstance(raw_right, str) and raw_right.startswith("$.")
        else raw_right
    )

    if op == "eq":
        return bool(left == right)
    if op == "neq":
        return bool(left != right)
    if op == "in":
        return left in right if isinstance(right, (list, tuple, str, dict)) else False
    if op == "not_in":
        return left not in right if isinstance(right, (list, tuple, str, dict)) else False

    try:
        if op == "gt":
            return bool(left > right)
        if op == "gte":
            return bool(left >= right)
        if op == "lt":
            return bool(left < right)
        if op == "lte":
            return bool(left <= right)
    except TypeError as exc:
        raise SafeExpressionError(f"Incompatible comparison types for '{op}': {exc}") from exc

    raise SafeExpressionError(f"Unsupported operator: {op!r}")


def validate_expression(
    expr: str | dict[str, Any], *, max_nodes: int = 64, max_depth: int = 12
) -> None:
    """Validate a string AST expression or structured JSON condition without executing it."""
    if isinstance(expr, str):
        if not expr.strip():
            raise SafeExpressionError("Expression string cannot be empty.")
        try:
            tree = ast.parse(expr, mode="eval")
        except SyntaxError as exc:
            raise SafeExpressionError(f"Invalid expression syntax: {exc.msg}") from exc
        _validate_ast_node(tree, depth=1, max_depth=max_depth, counter=[0], max_nodes=max_nodes)
        return

    if isinstance(expr, dict):
        _validate_json_condition(
            expr, depth=1, max_depth=max_depth, counter=[0], max_nodes=max_nodes
        )
        return

    raise SafeExpressionError(f"Unsupported expression type: {type(expr).__name__}")


def evaluate_expression(
    expr: str | dict[str, Any],
    context: dict[str, Any],
    *,
    max_nodes: int = 64,
    max_depth: int = 12,
) -> Any:
    """Safely validate and evaluate a string AST expression or structured JSON condition."""
    validate_expression(expr, max_nodes=max_nodes, max_depth=max_depth)
    if isinstance(expr, str):
        tree = ast.parse(expr, mode="eval")
        return _eval_ast_node(tree, context)
    assert isinstance(expr, dict)
    return _eval_json_condition(expr, context)


def resolve_input_mapping(mapping: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """Resolve '$.*' template bindings in a capability step's input_mapping."""
    resolved: dict[str, Any] = {}
    for key, value in mapping.items():
        if isinstance(value, str) and value.startswith("$."):
            resolved[key] = _resolve_safe_path(value, context, allow_missing=False)
        elif isinstance(value, dict):
            resolved[key] = resolve_input_mapping(value, context)
        elif isinstance(value, list):
            resolved[key] = [
                _resolve_safe_path(item, context, allow_missing=False)
                if isinstance(item, str) and item.startswith("$.")
                else item
                for item in value
            ]
        else:
            resolved[key] = value
    return resolved

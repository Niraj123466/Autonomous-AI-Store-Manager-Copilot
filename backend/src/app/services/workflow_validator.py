"""Deterministic WorkflowValidator for DAG blueprints (Phase 3 C.3)."""

import re
import uuid
from collections import deque
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.services.capability_registry_service import (
    CapabilityNotFoundError,
    CapabilityRegistryError,
    CapabilityRegistryService,
    is_capability_executable,
)
from app.services.workflow_expression import SafeExpressionError, validate_expression

MAX_WORKFLOW_STEPS = 50
MAX_WORKFLOW_DEPTH = 20
MAX_EXPRESSION_NODES = 64
MAX_PARALLEL_STEPS_LIMIT = 16

_STEP_KEY_RE = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")
_ALLOWED_STEP_TYPES = frozenset({"capability", "condition"})
_ALLOWED_JOIN_MODES = frozenset({"all_done", "any_completed"})
_ALLOWED_ON_FAILURE = frozenset({"fail_fast", "continue_on_error", "fallback"})


class WorkflowValidationError(Exception):
    """Raised when a workflow definition fails deterministic validation."""

    def __init__(self, errors: list[str]) -> None:
        self.errors = errors
        super().__init__("; ".join(errors))


class WorkflowValidationResult(BaseModel):
    """Structured result of deterministic workflow validation."""

    is_valid: bool
    topological_order: list[str] = Field(default_factory=list)
    max_depth: int = 0
    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    resolved_capabilities: dict[str, uuid.UUID] = Field(default_factory=dict)


class WorkflowValidator:
    """Validates workflow DAGs, schemas, expressions, and capability bindings."""

    def __init__(self, db: Session) -> None:
        self.db = db
        self._registry = CapabilityRegistryService(db)

    def _resolve_capability(
        self,
        capability_key: str,
        *,
        organization_id: uuid.UUID | None,
        store_id: uuid.UUID | None,
    ) -> tuple[uuid.UUID, uuid.UUID, dict[str, Any]]:
        definition = None
        if organization_id is not None and store_id is not None:
            definition = self._registry.repo.get_definition_by_scope_key(
                organization_id=organization_id,
                store_id=store_id,
                capability_key=capability_key,
            )
        if definition is None and organization_id is not None:
            definition = self._registry.repo.get_definition_by_scope_key(
                organization_id=organization_id,
                store_id=None,
                capability_key=capability_key,
            )
        if definition is None:
            definition = self._registry.repo.get_global_definition_by_key(capability_key)
        if definition is None:
            raise CapabilityNotFoundError(f"Capability '{capability_key}' not found.")
        if definition.lifecycle_status != "enabled" or not definition.is_enabled:
            raise CapabilityRegistryError(
                f"Capability '{capability_key}' is not enabled "
                f"(status='{definition.lifecycle_status}')."
            )
        if definition.active_version_id is None:
            raise CapabilityRegistryError(
                f"Capability '{capability_key}' has no active published version."
            )
        version = self._registry.repo.get_version_by_id(definition.active_version_id)
        if version is None or version.version_status != "published":
            raise CapabilityRegistryError(
                f"Capability '{capability_key}' active version is not published."
            )
        if not is_capability_executable(definition.capability_source, definition.capability_key):
            raise CapabilityRegistryError(
                f"Capability '{capability_key}' is registered but has no implemented "
                "execution handler."
            )
        return definition.id, version.id, dict(version.input_schema_json or {})

    @staticmethod
    def _collect_step_refs(obj: Any) -> set[str]:
        refs: set[str] = set()
        if isinstance(obj, str) and obj.startswith("$.steps."):
            parts = obj.split(".")
            if len(parts) >= 3:
                refs.add(parts[2].split("[")[0])
        elif isinstance(obj, dict):
            for v in obj.values():
                refs.update(WorkflowValidator._collect_step_refs(v))
        elif isinstance(obj, list):
            for item in obj:
                refs.update(WorkflowValidator._collect_step_refs(item))
        return refs

    def validate(
        self,
        steps_spec: list[dict[str, Any]],
        *,
        organization_id: uuid.UUID | None,
        store_id: uuid.UUID | None,
        max_parallel_steps: int = 4,
        retry_policy: dict[str, Any] | None = None,
    ) -> WorkflowValidationResult:
        """Deterministically validate a workflow DAG specification."""
        errors: list[str] = []
        warnings: list[str] = []
        resolved_caps: dict[str, uuid.UUID] = {}

        if not (1 <= max_parallel_steps <= MAX_PARALLEL_STEPS_LIMIT):
            errors.append(
                f"max_parallel_steps must be between 1 and {MAX_PARALLEL_STEPS_LIMIT}."
            )

        if not isinstance(steps_spec, list) or len(steps_spec) == 0:
            return WorkflowValidationResult(
                is_valid=False, errors=[*errors, "Workflow must contain at least one step."]
            )
        if len(steps_spec) > MAX_WORKFLOW_STEPS:
            return WorkflowValidationResult(
                is_valid=False,
                errors=[*errors, f"Workflow exceeds max step count ({MAX_WORKFLOW_STEPS})."],
            )

        if retry_policy:
            self._validate_retry_policy(retry_policy, "workflow", errors)

        steps_by_key: dict[str, dict[str, Any]] = {}
        for idx, step in enumerate(steps_spec):
            if not isinstance(step, dict):
                errors.append(f"Step at index {idx} must be an object.")
                continue
            key = step.get("step_key")
            if not isinstance(key, str) or not _STEP_KEY_RE.match(key):
                errors.append(f"Step at index {idx} has invalid step_key: {key!r}.")
                continue
            if key in steps_by_key:
                errors.append(f"Duplicate step_key: '{key}'.")
                continue
            steps_by_key[key] = step

        # Structural & dependency checks
        adj: dict[str, list[str]] = {k: [] for k in steps_by_key}
        in_degree: dict[str, int] = dict.fromkeys(steps_by_key, 0)

        for key, step in steps_by_key.items():
            step_type = step.get("step_type")
            if step_type not in _ALLOWED_STEP_TYPES:
                errors.append(f"Step '{key}' has unsupported step_type: {step_type!r}.")

            deps = step.get("depends_on", [])
            if not isinstance(deps, list):
                errors.append(f"Step '{key}' depends_on must be a list.")
                deps = []
            seen_deps: set[str] = set()
            for dep in deps:
                if dep == key:
                    errors.append(f"Step '{key}' cannot depend on itself.")
                elif dep not in steps_by_key:
                    errors.append(f"Step '{key}' references unknown dependency '{dep}'.")
                elif dep not in seen_deps:
                    seen_deps.add(dep)
                    adj[dep].append(key)
                    in_degree[key] += 1

            join_mode = step.get("join_mode", "all_done")
            if join_mode not in _ALLOWED_JOIN_MODES:
                errors.append(f"Step '{key}' has invalid join_mode: {join_mode!r}.")

            on_failure = step.get("on_failure", "fail_fast")
            if on_failure not in _ALLOWED_ON_FAILURE:
                errors.append(f"Step '{key}' has invalid on_failure: {on_failure!r}.")
            elif on_failure == "fallback":
                fb = step.get("fallback_step_key")
                if not isinstance(fb, str) or fb not in steps_by_key or fb == key:
                    errors.append(
                        f"Step '{key}' with on_failure='fallback' requires valid fallback_step_key."
                    )

            step_retry = step.get("retry_policy")
            if step_retry is not None:
                if not isinstance(step_retry, dict):
                    errors.append(f"Step '{key}' retry_policy must be a dict.")
                else:
                    self._validate_retry_policy(step_retry, f"step '{key}'", errors)

            when_expr = step.get("when")
            if when_expr is not None:
                try:
                    validate_expression(when_expr, max_nodes=MAX_EXPRESSION_NODES)
                except SafeExpressionError as exc:
                    errors.append(f"Step '{key}' invalid 'when' expression: {exc}")

            if step_type == "condition":
                cond_expr = step.get("condition", when_expr)
                if cond_expr is None:
                    errors.append(f"Condition step '{key}' requires 'condition' or 'when'.")
                else:
                    try:
                        validate_expression(cond_expr, max_nodes=MAX_EXPRESSION_NODES)
                    except SafeExpressionError as exc:
                        errors.append(f"Condition step '{key}' invalid expression: {exc}")

        # Topological sort (Kahn's algorithm) & depth calculation
        queue: deque[str] = deque(k for k, deg in in_degree.items() if deg == 0)
        topo_order: list[str] = []
        depth_map: dict[str, int] = dict.fromkeys(steps_by_key, 1)
        ancestors: dict[str, set[str]] = {k: set() for k in steps_by_key}

        while queue:
            curr = queue.popleft()
            topo_order.append(curr)
            for nxt in adj[curr]:
                depth_map[nxt] = max(depth_map[nxt], depth_map[curr] + 1)
                ancestors[nxt].add(curr)
                ancestors[nxt].update(ancestors[curr])
                in_degree[nxt] -= 1
                if in_degree[nxt] == 0:
                    queue.append(nxt)

        if len(topo_order) != len(steps_by_key):
            errors.append("Workflow DAG contains a cycle.")
            return WorkflowValidationResult(
                is_valid=False,
                errors=errors,
                warnings=warnings,
                resolved_capabilities=resolved_caps,
            )

        max_depth = max(depth_map.values(), default=0)
        if max_depth > MAX_WORKFLOW_DEPTH:
            errors.append(f"Workflow DAG depth {max_depth} exceeds max ({MAX_WORKFLOW_DEPTH}).")

        # Capability resolution & input mapping checks
        for key in topo_order:
            step = steps_by_key[key]
            if step.get("step_type") != "capability":
                continue
            cap_key = step.get("capability_key")
            if not isinstance(cap_key, str) or not cap_key.strip():
                errors.append(f"Capability step '{key}' requires 'capability_key'.")
                continue

            try:
                _, ver_id, input_schema = self._resolve_capability(
                    cap_key, organization_id=organization_id, store_id=store_id
                )
                resolved_caps[key] = ver_id
            except CapabilityRegistryError as exc:
                errors.append(f"Step '{key}': {exc}")
                continue

            mapping = step.get("input_mapping", {})
            if not isinstance(mapping, dict):
                errors.append(f"Step '{key}' input_mapping must be a dict.")
                continue

            required_fields = input_schema.get("required", [])
            if isinstance(required_fields, list):
                for req in required_fields:
                    if req not in mapping:
                        errors.append(
                            f"Step '{key}' missing required capability input '{req}'."
                        )

            if input_schema.get("additionalProperties") is False:
                allowed_props = set((input_schema.get("properties") or {}).keys())
                extra = set(mapping.keys()) - allowed_props
                if extra:
                    errors.append(
                        f"Step '{key}' provides unknown input fields {sorted(extra)} "
                        f"for '{cap_key}'."
                    )

            for ref_step in self._collect_step_refs(mapping):
                if ref_step not in ancestors[key]:
                    errors.append(
                        f"Step '{key}' input_mapping references '{ref_step}' "
                        "which is not an upstream dependency."
                    )

        return WorkflowValidationResult(
            is_valid=len(errors) == 0,
            topological_order=topo_order,
            max_depth=max_depth,
            errors=errors,
            warnings=warnings,
            resolved_capabilities=resolved_caps,
        )

    def validate_or_raise(
        self,
        steps_spec: list[dict[str, Any]],
        *,
        organization_id: uuid.UUID | None,
        store_id: uuid.UUID | None,
        max_parallel_steps: int = 4,
        retry_policy: dict[str, Any] | None = None,
    ) -> WorkflowValidationResult:
        result = self.validate(
            steps_spec,
            organization_id=organization_id,
            store_id=store_id,
            max_parallel_steps=max_parallel_steps,
            retry_policy=retry_policy,
        )
        if not result.is_valid:
            raise WorkflowValidationError(result.errors)
        return result

    @staticmethod
    def _validate_retry_policy(policy: dict[str, Any], label: str, errors: list[str]) -> None:
        max_r = policy.get("max_retries")
        if max_r is not None and (not isinstance(max_r, int) or not (0 <= max_r <= 5)):
            errors.append(f"{label} retry_policy.max_retries must be an integer in [0, 5].")
        backoff = policy.get("backoff_seconds")
        if backoff is not None and (
            not isinstance(backoff, (int, float)) or not (1 <= backoff <= 600)
        ):
            errors.append(f"{label} retry_policy.backoff_seconds must be in [1, 600].")

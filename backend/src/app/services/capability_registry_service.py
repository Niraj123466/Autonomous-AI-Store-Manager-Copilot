"""Universal Capability Registry Service (Phase 2 Milestone B.1)."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.models.capability import CapabilityDefinition, CapabilityHealth, CapabilityVersion
from app.models.mcp_server import MCPServer
from app.models.mcp_tool import MCPTool
from app.repositories.capability_repository import CapabilityRepository
from app.schemas.capability import (
    ApprovalRequirementsContract,
    AuditMetadataContract,
    CapabilityDefinitionRead,
    CapabilityHealthRead,
    CapabilityRegisterRequest,
    CapabilityVersionRead,
    DepartmentSlug,
    DependenciesContract,
    PlannerCapabilityItem,
    RequiredPermissionsContract,
    TimeoutRetryPolicyContract,
    UniversalCapabilityContract,
    build_mcp_capability_key,
    compute_schema_hash,
)
from app.services import audit_service

DEFAULT_CIRCUIT_FAILURE_THRESHOLD = 5
DEFAULT_CIRCUIT_OPEN_SECONDS = 60

IMPLEMENTED_INTERNAL_CAPABILITY_KEYS: frozenset[str] = frozenset(
    {
        "internal.wms.list_inventory",
        "internal.wms.replenish_shelf",
        "internal.task_desk.create_ticket",
        "internal.pos.get_daily_summary",
        "internal.erp.create_purchase_order",
    }
)


def is_capability_executable(capability_source: str, capability_key: str) -> bool:
    """Return True iff the capability has a supported workflow execution handler.

    - internal: only the 5 implemented internal handler keys.
    - mcp: dispatched dynamically through _execute_mcp with full governance/SSRF checks.
    - analytics, platform, and unknown sources: excluded from ordinary workflow steps.
    """
    if capability_source == "internal":
        return capability_key in IMPLEMENTED_INTERNAL_CAPABILITY_KEYS
    return capability_source == "mcp"

_ALLOWED_LIFECYCLE_TRANSITIONS: dict[str, set[str]] = {
    "registered": {"validated"},
    "validated": {"authorized"},
    "authorized": {"enabled", "disabled"},
    "enabled": {"disabled", "deprecated", "validated"},
    "disabled": {"enabled", "deprecated", "validated"},
    "deprecated": {"retired"},
    "retired": set(),
}


class CapabilityRegistryError(Exception):
    """Base error for Capability Registry operations."""


class CapabilityNotFoundError(CapabilityRegistryError):
    """Raised when a capability definition or version cannot be found."""


class CapabilityConflictError(CapabilityRegistryError):
    """Raised on duplicate canonical capability_key or global built-in shadowing."""


class InvalidLifecycleTransitionError(CapabilityRegistryError):
    """Raised when a capability lifecycle state transition violates the 5-state trust model."""


class ImmutableVersionError(CapabilityRegistryError):
    """Raised when attempting to mutate a published capability version."""


class GlobalTemplateProtectionError(CapabilityRegistryError):
    """Raised when a tenant actor attempts to modify a platform-global capability template."""


class CapabilityValidationError(CapabilityRegistryError):
    """Raised when capability contract, schema, or scope validation fails."""


class CapabilityIntegrityError(CapabilityValidationError):
    """Raised when capability schema_hash or spec_hash fails integrity verification."""


def _escape_untrusted_delimiters(text: str) -> str:
    """Escape untrusted delimiter tags before wrapping external MCP descriptions."""
    return (
        text.replace("<untrusted_data", "&lt;untrusted_data")
        .replace("</untrusted_data>", "&lt;/untrusted_data&gt;")
    )


def wrap_untrusted_mcp_description(description: str | None) -> str | None:
    """Wrap untrusted external MCP description in <untrusted_data> delimiters."""
    if description is None:
        return None
    escaped = _escape_untrusted_delimiters(description)
    return f'<untrusted_data source="mcp_desc">{escaped}</untrusted_data>'


class CapabilityRegistryService:
    """Service managing capability registration, lifecycle, versioning, drift, and health."""

    def __init__(self, db: Session) -> None:
        self.db = db
        self.repo = CapabilityRepository(db)

    def _assert_transition_allowed(self, current: str, target: str) -> None:
        allowed = _ALLOWED_LIFECYCLE_TRANSITIONS.get(current, set())
        if target not in allowed:
            raise InvalidLifecycleTransitionError(
                f"Invalid capability lifecycle transition: '{current}' -> '{target}'."
            )

    def _assert_tenant_can_mutate(
        self,
        definition: CapabilityDefinition,
        *,
        actor_role: str,
        actor_org_id: uuid.UUID | None,
        allow_system_global: bool = False,
    ) -> None:
        if definition.organization_id is None:
            if not allow_system_global:
                raise GlobalTemplateProtectionError(
                    "Platform-global capability templates (organization_id IS NULL) "
                    "cannot be modified by tenant users."
                )
            return
        if actor_org_id is not None and definition.organization_id != actor_org_id:
            raise GlobalTemplateProtectionError(
                "Cross-organization capability modification is forbidden."
            )
        if actor_role not in {"Administrator", "system_sync", "system_worker"}:
            raise CapabilityValidationError(
                f"Role '{actor_role}' is not authorized to mutate capability governance state."
            )

    def register_capability(
        self,
        request: CapabilityRegisterRequest,
        *,
        actor_user_id: uuid.UUID | None = None,
        actor_role: str = "Administrator",
        allow_global_registration: bool = False,
    ) -> tuple[CapabilityDefinitionRead, CapabilityVersionRead]:
        """Register a new capability in 'registered' / 'draft' state (never auto-enabled)."""
        contract = request.contract

        if request.organization_id is None:
            if request.store_id is not None:
                raise CapabilityValidationError(
                    "Global capabilities (organization_id IS NULL) must have store_id=None."
                )
            if not allow_global_registration:
                raise GlobalTemplateProtectionError(
                    "Tenant users cannot register platform-global capabilities."
                )

        if contract.capability_source == "mcp" and request.mcp_tool_id is None:
            raise CapabilityValidationError("MCP capabilities must specify mcp_tool_id.")
        if contract.capability_source != "mcp" and request.mcp_tool_id is not None:
            raise CapabilityValidationError(
                "Non-MCP capabilities must not specify mcp_tool_id."
            )

        # Prevent tenant shadowing of global built-ins
        if request.organization_id is not None:
            global_existing = self.repo.get_global_definition_by_key(contract.capability_key)
            if global_existing is not None:
                audit_service.record_event(
                    self.db,
                    event_type="capability.conflict_detected",
                    outcome="denied",
                    visibility_scope="admin_only",
                    organization_id=request.organization_id,
                    store_id=request.store_id,
                    actor_user_id=actor_user_id,
                    actor_role=actor_role,
                    target_type="capability_definition",
                    target_id=contract.capability_key,
                    details={"reason": "shadow_global_builtin"},
                )
                raise CapabilityConflictError(
                    f"Capability key '{contract.capability_key}' is reserved by a "
                    "platform-global built-in template."
                )

        # Prevent duplicate key in the same scope
        existing = self.repo.get_definition_by_scope_key(
            organization_id=request.organization_id,
            store_id=request.store_id,
            capability_key=contract.capability_key,
        )
        if existing is not None:
            audit_service.record_event(
                self.db,
                event_type="capability.conflict_detected",
                outcome="denied",
                visibility_scope="admin_only",
                organization_id=request.organization_id,
                store_id=request.store_id,
                actor_user_id=actor_user_id,
                actor_role=actor_role,
                target_type="capability_definition",
                target_id=contract.capability_key,
                details={"reason": "duplicate_scope_key", "existing_id": str(existing.id)},
            )
            raise CapabilityConflictError(
                f"Capability key '{contract.capability_key}' already exists in this scope."
            )

        definition = CapabilityDefinition(
            organization_id=request.organization_id,
            store_id=request.store_id,
            capability_key=contract.capability_key,
            name=contract.name,
            description=contract.description,
            capability_source=contract.capability_source,
            department=contract.department,
            category=contract.category,
            mcp_tool_id=request.mcp_tool_id,
            lifecycle_status="registered",
            is_enabled=False,
            active_version_id=None,
            creation_source=request.creation_source,
            created_by_user_id=actor_user_id,
        )
        self.repo.create_definition(definition)

        version = CapabilityVersion(
            organization_id=request.organization_id,
            store_id=request.store_id,
            capability_definition_id=definition.id,
            version_number=1,
            version_status="draft",
            rw_classification=contract.rw_classification,
            side_effect_class=contract.side_effect_class,
            risk_level=contract.risk_level,
            autonomy_eligibility=contract.autonomy_eligibility,
            scope_support=contract.scope_support,
            idempotency_mode=contract.idempotency_mode,
            verification_mode=contract.verification_mode,
            required_permissions_json=contract.required_permissions.model_dump(mode="json"),
            input_schema_json=contract.input_schema_json,
            output_schema_json=contract.output_schema_json,
            timeout_retry_policy_json=contract.timeout_retry_policy.model_dump(mode="json"),
            dependencies_json=contract.dependencies_json.model_dump(mode="json"),
            approval_requirements_json=contract.approval_requirements.model_dump(mode="json"),
            audit_metadata_json=contract.audit_metadata_json.model_dump(mode="json"),
            ui_metadata_json=contract.ui_metadata_json,
            schema_hash=contract.compute_schema_hash(),
            spec_hash=contract.compute_spec_hash(),
            created_by_user_id=actor_user_id,
        )
        self.repo.create_version(version)
        self.repo.get_or_create_health(
            definition.id,
            organization_id=request.organization_id,
            store_id=request.store_id,
        )

        audit_service.record_event(
            self.db,
            event_type="capability.registered",
            outcome="success",
            visibility_scope="admin_only",
            organization_id=request.organization_id,
            store_id=request.store_id,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            target_type="capability_definition",
            target_id=str(definition.id),
            details={
                "capability_key": definition.capability_key,
                "capability_source": definition.capability_source,
                "version_number": 1,
            },
        )
        return (
            CapabilityDefinitionRead.model_validate(definition),
            CapabilityVersionRead.model_validate(version),
        )

    def register_mcp_tool_capability(
        self,
        *,
        server: MCPServer,
        tool: MCPTool,
        department: DepartmentSlug = "custom",
        category: str = "mcp_external",
        actor_user_id: uuid.UUID | None = None,
        actor_role: str = "Administrator",
    ) -> tuple[CapabilityDefinitionRead, CapabilityVersionRead]:
        """Normalize and register a discovered MCPTool with default-deny security settings."""
        canonical_key = build_mcp_capability_key(server.server_slug, tool.name)
        allowed_roles = tool.action_policy_json.get("allowed_roles") or ["Administrator"]
        contract = UniversalCapabilityContract(
            capability_key=canonical_key,
            name=tool.name,
            description=tool.description,
            department=department,
            category=category,
            capability_source="mcp",
            version_number=1,
            version_status="draft",
            lifecycle_status="registered",
            is_enabled=False,
            input_schema_json=tool.input_schema_json,
            output_schema_json=tool.output_schema_json,
            required_permissions=RequiredPermissionsContract(roles=allowed_roles, scopes=[]),
            scope_support="store_required" if server.store_id is not None else "org_or_store",
            rw_classification="write",
            side_effect_class="external_mcp",
            idempotency_mode="non_idempotent",
            timeout_retry_policy=TimeoutRetryPolicyContract(
                timeout_seconds=server.timeout_seconds,
                connect_timeout_seconds=server.connect_timeout_seconds,
                max_retries=0,
                retry_on_read_only_only=True,
            ),
            verification_mode="operator_reconciliation",
            dependencies_json=DependenciesContract(mcp_server_id=server.id),
            autonomy_eligibility="h_approval_required",
            approval_requirements=ApprovalRequirementsContract(
                default_class="H",
                require_initiator_confirm=True,
            ),
            risk_level="high",
            audit_metadata_json=AuditMetadataContract(visibility_scope="admin_only"),
        )
        return self.register_capability(
            CapabilityRegisterRequest(
                contract=contract,
                organization_id=server.organization_id,
                store_id=server.store_id,
                mcp_tool_id=tool.id,
                creation_source="mcp_discovery",
            ),
            actor_user_id=actor_user_id,
            actor_role=actor_role,
        )

    def verify_version_contract_and_hashes(
        self,
        definition: CapabilityDefinition,
        version: CapabilityVersion,
        *,
        actor_user_id: uuid.UUID | None = None,
        actor_role: str = "system_sync",
    ) -> UniversalCapabilityContract:
        """Re-validate stored version contract and verify schema_hash/spec_hash integrity."""
        try:
            contract = UniversalCapabilityContract.model_validate(
                {
                    "capability_key": definition.capability_key,
                    "name": definition.name,
                    "description": definition.description,
                    "department": definition.department,
                    "category": definition.category,
                    "capability_source": definition.capability_source,
                    "version_number": version.version_number,
                    "version_status": version.version_status,
                    "lifecycle_status": definition.lifecycle_status,
                    "is_enabled": definition.is_enabled,
                    "input_schema_json": version.input_schema_json,
                    "output_schema_json": version.output_schema_json,
                    "required_permissions": version.required_permissions_json,
                    "scope_support": version.scope_support,
                    "rw_classification": version.rw_classification,
                    "side_effect_class": version.side_effect_class,
                    "idempotency_mode": version.idempotency_mode,
                    "timeout_retry_policy": version.timeout_retry_policy_json,
                    "verification_mode": version.verification_mode,
                    "dependencies_json": version.dependencies_json,
                    "autonomy_eligibility": version.autonomy_eligibility,
                    "approval_requirements": version.approval_requirements_json,
                    "risk_level": version.risk_level,
                    "audit_metadata_json": version.audit_metadata_json,
                    "ui_metadata_json": version.ui_metadata_json,
                }
            )
        except ValidationError as exc:
            raise CapabilityValidationError(
                f"Capability contract validation failed: {exc}"
            ) from exc

        expected_schema_hash = contract.compute_schema_hash()
        expected_spec_hash = contract.compute_spec_hash()
        spec_hash_matches = version.spec_hash == expected_spec_hash
        if (
            not spec_hash_matches
            and definition.creation_source == "system_seed"
            and version.version_number == 1
            and version.dependencies_json == {}
        ):
            # 0015 system_seed v1 omitted empty "dependencies" key from canonical spec_hash
            from app.schemas.capability import compute_sha256_hex

            seed_spec_hash = compute_sha256_hex(
                {
                    "capability_key": contract.capability_key,
                    "version_number": contract.version_number,
                    "rw_classification": contract.rw_classification,
                    "side_effect_class": contract.side_effect_class,
                    "risk_level": contract.risk_level,
                    "autonomy_eligibility": contract.autonomy_eligibility,
                    "scope_support": contract.scope_support,
                    "idempotency_mode": contract.idempotency_mode,
                    "verification_mode": contract.verification_mode,
                    "required_permissions": contract.required_permissions.model_dump(mode="json"),
                    "input_schema": contract.input_schema_json,
                    "output_schema": contract.output_schema_json,
                    "timeout_retry_policy": version.timeout_retry_policy_json,
                    "approval_requirements": version.approval_requirements_json,
                    "audit_metadata": version.audit_metadata_json,
                }
            )
            spec_hash_matches = version.spec_hash == seed_spec_hash

        if version.schema_hash != expected_schema_hash or not spec_hash_matches:
            audit_service.record_event(
                self.db,
                event_type="security.integrity_violation",
                outcome="denied",
                visibility_scope="admin_only",
                organization_id=definition.organization_id,
                store_id=definition.store_id,
                actor_user_id=actor_user_id,
                actor_role=actor_role,
                target_type="capability_version",
                target_id=str(version.id),
                details={
                    "capability_key": definition.capability_key,
                    "stored_schema_hash": version.schema_hash,
                    "expected_schema_hash": expected_schema_hash,
                    "stored_spec_hash": version.spec_hash,
                    "expected_spec_hash": expected_spec_hash,
                },
            )
            raise CapabilityIntegrityError(
                "Capability version failed schema_hash or spec_hash integrity verification."
            )
        return contract

    def validate_capability(
        self,
        definition_id: uuid.UUID,
        *,
        actor_user_id: uuid.UUID | None = None,
        actor_role: str = "Administrator",
        actor_org_id: uuid.UUID | None = None,
    ) -> CapabilityDefinitionRead:
        """Transition capability from 'registered' -> 'validated' after schema/context checks."""
        definition = self.repo.get_definition_by_id(definition_id)
        if definition is None:
            raise CapabilityNotFoundError(f"CapabilityDefinition {definition_id} not found.")
        self._assert_tenant_can_mutate(
            definition, actor_role=actor_role, actor_org_id=actor_org_id
        )
        self._assert_transition_allowed(definition.lifecycle_status, "validated")

        latest = self.repo.get_latest_version(definition.id)
        if latest is None:
            raise CapabilityValidationError("Capability has no version to validate.")

        self.verify_version_contract_and_hashes(
            definition,
            latest,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
        )

        if definition.capability_source == "mcp":
            if definition.mcp_tool_id is None:
                raise CapabilityValidationError("MCP capability must bind mcp_tool_id.")
            tool = self.db.get(MCPTool, definition.mcp_tool_id)
            if tool is None:
                raise CapabilityValidationError("Backing MCPTool not found.")
            if tool.validation_status != "valid":
                raise CapabilityValidationError(
                    f"Backing MCPTool validation_status is '{tool.validation_status}'."
                )
            server = self.db.get(MCPServer, tool.server_id)
            if server is None or server.deleted_at is not None:
                raise CapabilityValidationError("Backing MCPServer not found or deleted.")
            if server.tenant_context_mode == "unconfigured":
                audit_service.record_event(
                    self.db,
                    event_type="mcp.tenant_context_unconfigured",
                    outcome="denied",
                    visibility_scope="admin_only",
                    organization_id=definition.organization_id,
                    store_id=definition.store_id,
                    actor_user_id=actor_user_id,
                    actor_role=actor_role,
                    target_type="capability_definition",
                    target_id=str(definition.id),
                )
                raise CapabilityValidationError(
                    "MCP server tenant_context_mode is 'unconfigured' (fail-closed)."
                )
            expected_key = build_mcp_capability_key(server.server_slug, tool.name)
            if definition.capability_key != expected_key:
                raise CapabilityValidationError(
                    f"MCP capability_key '{definition.capability_key}' does not match "
                    f"canonical key '{expected_key}'."
                )
            if latest.dependencies_json.get("mcp_server_id") != str(server.id):
                raise CapabilityValidationError(
                    "MCP capability dependencies_json.mcp_server_id must match backing server."
                )

        definition.lifecycle_status = "validated"
        definition.is_enabled = False
        self.db.flush()

        audit_service.record_event(
            self.db,
            event_type="capability.validated",
            outcome="success",
            visibility_scope="admin_only",
            organization_id=definition.organization_id,
            store_id=definition.store_id,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            target_type="capability_definition",
            target_id=str(definition.id),
            details={"capability_key": definition.capability_key},
        )
        return CapabilityDefinitionRead.model_validate(definition)

    def authorize_capability(
        self,
        definition_id: uuid.UUID,
        *,
        version_id: uuid.UUID | None = None,
        actor_user_id: uuid.UUID | None = None,
        actor_role: str = "Administrator",
        actor_org_id: uuid.UUID | None = None,
    ) -> tuple[CapabilityDefinitionRead, CapabilityVersionRead]:
        """Authorize capability ('validated' -> 'authorized') and publish the target version."""
        if actor_role != "Administrator":
            raise CapabilityValidationError("Only Administrator may authorize capabilities.")

        definition = self.repo.get_definition_by_id(definition_id)
        if definition is None:
            raise CapabilityNotFoundError(f"CapabilityDefinition {definition_id} not found.")
        self._assert_tenant_can_mutate(
            definition, actor_role=actor_role, actor_org_id=actor_org_id
        )
        self._assert_transition_allowed(definition.lifecycle_status, "authorized")

        version = (
            self.repo.get_version_by_id(version_id)
            if version_id is not None
            else self.repo.get_latest_version(definition.id)
        )
        if version is None or version.capability_definition_id != definition.id:
            raise CapabilityNotFoundError("Target CapabilityVersion not found for this definition.")

        self.verify_version_contract_and_hashes(
            definition,
            version,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
        )

        now = datetime.now(UTC)
        if version.version_status != "published":
            version.version_status = "published"
            version.approved_by_user_id = actor_user_id
            version.approved_at = now
            version.published_at = now

        definition.active_version_id = version.id
        definition.lifecycle_status = "authorized"
        definition.is_enabled = False
        self.db.flush()

        audit_service.record_event(
            self.db,
            event_type="capability.authorized",
            outcome="success",
            visibility_scope="admin_only",
            organization_id=definition.organization_id,
            store_id=definition.store_id,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            target_type="capability_definition",
            target_id=str(definition.id),
            details={
                "capability_key": definition.capability_key,
                "version_id": str(version.id),
                "version_number": version.version_number,
            },
        )
        return (
            CapabilityDefinitionRead.model_validate(definition),
            CapabilityVersionRead.model_validate(version),
        )

    def enable_capability(
        self,
        definition_id: uuid.UUID,
        *,
        actor_user_id: uuid.UUID | None = None,
        actor_role: str = "Administrator",
        actor_org_id: uuid.UUID | None = None,
    ) -> CapabilityDefinitionRead:
        """Enable an authorized or disabled capability ('authorized'|'disabled' -> 'enabled')."""
        if actor_role != "Administrator":
            raise CapabilityValidationError("Only Administrator may enable capabilities.")

        definition = self.repo.get_definition_by_id(definition_id)
        if definition is None:
            raise CapabilityNotFoundError(f"CapabilityDefinition {definition_id} not found.")
        self._assert_tenant_can_mutate(
            definition, actor_role=actor_role, actor_org_id=actor_org_id
        )
        self._assert_transition_allowed(definition.lifecycle_status, "enabled")

        if definition.active_version_id is None:
            raise CapabilityValidationError("Cannot enable capability without active_version_id.")
        active_ver = self.repo.get_version_by_id(definition.active_version_id)
        if active_ver is None or active_ver.version_status != "published":
            raise CapabilityValidationError("Active capability version must be 'published'.")

        health = self.repo.get_health(
            definition.id,
            organization_id=definition.organization_id,
            store_id=definition.store_id,
        )
        if health is not None and health.health_status in {"unavailable", "circuit_open"}:
            raise CapabilityValidationError(
                f"Cannot enable capability while health_status is '{health.health_status}'."
            )

        definition.lifecycle_status = "enabled"
        definition.is_enabled = True
        self.db.flush()

        audit_service.record_event(
            self.db,
            event_type="capability.enabled",
            outcome="success",
            visibility_scope="admin_only",
            organization_id=definition.organization_id,
            store_id=definition.store_id,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            target_type="capability_definition",
            target_id=str(definition.id),
            details={"capability_key": definition.capability_key},
        )
        return CapabilityDefinitionRead.model_validate(definition)

    def assert_executable(
        self,
        definition_id: uuid.UUID,
        *,
        version_id: uuid.UUID | None = None,
        store_id: uuid.UUID | None = None,
        actor_role: str | None = None,
        actor_user_id: uuid.UUID | None = None,
    ) -> tuple[CapabilityDefinitionRead, CapabilityVersionRead]:
        """Verify definition & version are enabled, published, healthy, and hash-valid."""
        definition = self.repo.get_definition_by_id(definition_id)
        if definition is None:
            raise CapabilityNotFoundError(f"CapabilityDefinition {definition_id} not found.")
        if definition.lifecycle_status != "enabled" or not definition.is_enabled:
            raise CapabilityValidationError(
                f"Capability '{definition.capability_key}' is not enabled "
                f"(status='{definition.lifecycle_status}')."
            )

        target_ver_id = version_id or definition.active_version_id
        if target_ver_id is None:
            raise CapabilityValidationError("Capability has no active_version_id.")
        version = self.repo.get_version_by_id(target_ver_id)
        if version is None or version.capability_definition_id != definition.id:
            raise CapabilityNotFoundError("CapabilityVersion not found for this definition.")
        if version.version_status != "published":
            raise CapabilityValidationError(
                f"CapabilityVersion {version.id} is '{version.version_status}', not 'published'."
            )

        self.verify_version_contract_and_hashes(
            definition,
            version,
            actor_user_id=actor_user_id,
            actor_role=actor_role or "system_worker",
        )

        health = self.repo.get_health(
            definition.id,
            organization_id=definition.organization_id,
            store_id=definition.store_id,
        )
        eff_health = self._resolve_effective_health(definition, health)
        if eff_health in {"unavailable", "circuit_open"}:
            raise CapabilityValidationError(
                f"Capability '{definition.capability_key}' is '{eff_health}'."
            )

        if actor_role is not None:
            allowed_roles = version.required_permissions_json.get("roles", [])
            if actor_role not in allowed_roles:
                raise CapabilityValidationError(
                    f"Role '{actor_role}' is not permitted for '{definition.capability_key}'."
                )

        if version.scope_support == "store_required" and store_id is None:
            raise CapabilityValidationError(
                f"Capability '{definition.capability_key}' requires store_id."
            )
        if version.scope_support == "org_only" and store_id is not None:
            raise CapabilityValidationError(
                f"Capability '{definition.capability_key}' is org_only and forbids store_id."
            )

        return (
            CapabilityDefinitionRead.model_validate(definition),
            CapabilityVersionRead.model_validate(version),
        )

    def disable_capability(
        self,
        definition_id: uuid.UUID,
        *,
        reason: str = "admin_disabled",
        actor_user_id: uuid.UUID | None = None,
        actor_role: str = "Administrator",
        actor_org_id: uuid.UUID | None = None,
    ) -> CapabilityDefinitionRead:
        """Disable an authorized or enabled capability."""
        definition = self.repo.get_definition_by_id(definition_id)
        if definition is None:
            raise CapabilityNotFoundError(f"CapabilityDefinition {definition_id} not found.")
        self._assert_tenant_can_mutate(
            definition, actor_role=actor_role, actor_org_id=actor_org_id
        )
        self._assert_transition_allowed(definition.lifecycle_status, "disabled")

        definition.lifecycle_status = "disabled"
        definition.is_enabled = False
        self.db.flush()

        audit_service.record_event(
            self.db,
            event_type="capability.disabled",
            outcome="success",
            visibility_scope="admin_only",
            organization_id=definition.organization_id,
            store_id=definition.store_id,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            target_type="capability_definition",
            target_id=str(definition.id),
            details={"capability_key": definition.capability_key, "reason": reason},
        )
        return CapabilityDefinitionRead.model_validate(definition)

    def deprecate_capability(
        self,
        definition_id: uuid.UUID,
        *,
        sunset_at: datetime | None = None,
        replacement_capability_key: str | None = None,
        actor_user_id: uuid.UUID | None = None,
        actor_role: str = "Administrator",
        actor_org_id: uuid.UUID | None = None,
    ) -> CapabilityDefinitionRead:
        """Deprecate an enabled or disabled capability."""
        definition = self.repo.get_definition_by_id(definition_id)
        if definition is None:
            raise CapabilityNotFoundError(f"CapabilityDefinition {definition_id} not found.")
        self._assert_tenant_can_mutate(
            definition, actor_role=actor_role, actor_org_id=actor_org_id
        )
        self._assert_transition_allowed(definition.lifecycle_status, "deprecated")

        definition.lifecycle_status = "deprecated"
        definition.is_enabled = False
        definition.deprecated_at = datetime.now(UTC)
        definition.sunset_at = sunset_at
        definition.replacement_capability_key = replacement_capability_key
        self.db.flush()

        audit_service.record_event(
            self.db,
            event_type="capability.deprecated",
            outcome="success",
            visibility_scope="admin_only",
            organization_id=definition.organization_id,
            store_id=definition.store_id,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            target_type="capability_definition",
            target_id=str(definition.id),
            details={
                "capability_key": definition.capability_key,
                "replacement_capability_key": replacement_capability_key,
            },
        )
        return CapabilityDefinitionRead.model_validate(definition)

    def retire_capability(
        self,
        definition_id: uuid.UUID,
        *,
        actor_user_id: uuid.UUID | None = None,
        actor_role: str = "Administrator",
        actor_org_id: uuid.UUID | None = None,
    ) -> CapabilityDefinitionRead:
        """Retire a deprecated capability."""
        definition = self.repo.get_definition_by_id(definition_id)
        if definition is None:
            raise CapabilityNotFoundError(f"CapabilityDefinition {definition_id} not found.")
        self._assert_tenant_can_mutate(
            definition, actor_role=actor_role, actor_org_id=actor_org_id
        )
        self._assert_transition_allowed(definition.lifecycle_status, "retired")

        definition.lifecycle_status = "retired"
        definition.is_enabled = False
        self.db.flush()

        audit_service.record_event(
            self.db,
            event_type="capability.retired",
            outcome="success",
            visibility_scope="admin_only",
            organization_id=definition.organization_id,
            store_id=definition.store_id,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            target_type="capability_definition",
            target_id=str(definition.id),
            details={"capability_key": definition.capability_key},
        )
        return CapabilityDefinitionRead.model_validate(definition)

    def create_draft_version(
        self,
        definition_id: uuid.UUID,
        contract: UniversalCapabilityContract,
        *,
        actor_user_id: uuid.UUID | None = None,
        actor_role: str = "Administrator",
        actor_org_id: uuid.UUID | None = None,
    ) -> CapabilityVersionRead:
        """Create a new immutable-when-published draft version (v2+) without auto-enabling."""
        definition = self.repo.get_definition_by_id(definition_id)
        if definition is None:
            raise CapabilityNotFoundError(f"CapabilityDefinition {definition_id} not found.")
        self._assert_tenant_can_mutate(
            definition, actor_role=actor_role, actor_org_id=actor_org_id
        )
        if contract.capability_key != definition.capability_key:
            raise CapabilityValidationError(
                "New version capability_key must match parent definition."
            )

        latest = self.repo.get_latest_version(definition.id)
        next_num = 1 if latest is None else latest.version_number + 1
        version = CapabilityVersion(
            organization_id=definition.organization_id,
            store_id=definition.store_id,
            capability_definition_id=definition.id,
            version_number=next_num,
            version_status="draft",
            rw_classification=contract.rw_classification,
            side_effect_class=contract.side_effect_class,
            risk_level=contract.risk_level,
            autonomy_eligibility=contract.autonomy_eligibility,
            scope_support=contract.scope_support,
            idempotency_mode=contract.idempotency_mode,
            verification_mode=contract.verification_mode,
            required_permissions_json=contract.required_permissions.model_dump(mode="json"),
            input_schema_json=contract.input_schema_json,
            output_schema_json=contract.output_schema_json,
            timeout_retry_policy_json=contract.timeout_retry_policy.model_dump(mode="json"),
            dependencies_json=contract.dependencies_json.model_dump(mode="json"),
            approval_requirements_json=contract.approval_requirements.model_dump(mode="json"),
            audit_metadata_json=contract.audit_metadata_json.model_dump(mode="json"),
            ui_metadata_json=contract.ui_metadata_json,
            schema_hash=contract.compute_schema_hash(),
            spec_hash=contract.compute_spec_hash(),
            created_by_user_id=actor_user_id,
        )
        self.repo.create_version(version)
        return CapabilityVersionRead.model_validate(version)

    def publish_version_only(
        self,
        version_id: uuid.UUID,
        *,
        actor_user_id: uuid.UUID | None = None,
        actor_role: str = "Administrator",
        actor_org_id: uuid.UUID | None = None,
    ) -> CapabilityVersionRead:
        """Freeze a draft version as 'published' without changing definition authorization."""
        if actor_role != "Administrator":
            raise CapabilityValidationError("Only Administrator may publish capability versions.")
        version = self.repo.get_version_by_id(version_id)
        if version is None:
            raise CapabilityNotFoundError(f"CapabilityVersion {version_id} not found.")
        definition = self.repo.get_definition_by_id(version.capability_definition_id)
        if definition is None:
            raise CapabilityNotFoundError("Parent CapabilityDefinition not found.")
        self._assert_tenant_can_mutate(
            definition, actor_role=actor_role, actor_org_id=actor_org_id
        )
        if version.version_status == "published":
            raise ImmutableVersionError("Published capability versions are immutable.")

        now = datetime.now(UTC)
        version.version_status = "published"
        version.approved_by_user_id = actor_user_id
        version.approved_at = now
        version.published_at = now
        self.db.flush()
        return CapabilityVersionRead.model_validate(version)

    def handle_schema_drift(
        self,
        definition_id: uuid.UUID,
        *,
        new_input_schema: dict[str, Any],
        new_output_schema: dict[str, Any] | None = None,
        actor_user_id: uuid.UUID | None = None,
        actor_role: str = "system_sync",
    ) -> CapabilityVersionRead | None:
        """Detect schema_hash drift; create draft vN+1 and auto-disable capability."""
        definition = self.repo.get_definition_by_id(definition_id)
        if definition is None:
            raise CapabilityNotFoundError(f"CapabilityDefinition {definition_id} not found.")
        latest = self.repo.get_latest_version(definition.id)
        if latest is None:
            raise CapabilityNotFoundError("No existing version found for drift comparison.")

        new_schema_hash = compute_schema_hash(new_input_schema, new_output_schema)
        if new_schema_hash == latest.schema_hash:
            return None

        contract = UniversalCapabilityContract.model_validate(
            {
                "capability_key": definition.capability_key,
                "name": definition.name,
                "description": definition.description,
                "department": definition.department,
                "category": definition.category,
                "capability_source": definition.capability_source,
                "version_number": latest.version_number + 1,
                "version_status": "draft",
                "lifecycle_status": "validated",
                "is_enabled": False,
                "input_schema_json": new_input_schema,
                "output_schema_json": new_output_schema,
                "required_permissions": latest.required_permissions_json,
                "scope_support": latest.scope_support,
                "rw_classification": latest.rw_classification,
                "side_effect_class": latest.side_effect_class,
                "idempotency_mode": latest.idempotency_mode,
                "timeout_retry_policy": latest.timeout_retry_policy_json,
                "verification_mode": latest.verification_mode,
                "dependencies_json": latest.dependencies_json,
                "autonomy_eligibility": latest.autonomy_eligibility,
                "approval_requirements": latest.approval_requirements_json,
                "risk_level": latest.risk_level,
                "audit_metadata_json": latest.audit_metadata_json,
                "ui_metadata_json": latest.ui_metadata_json,
            }
        )
        new_version = CapabilityVersion(
            organization_id=definition.organization_id,
            store_id=definition.store_id,
            capability_definition_id=definition.id,
            version_number=latest.version_number + 1,
            version_status="draft",
            rw_classification=contract.rw_classification,
            side_effect_class=contract.side_effect_class,
            risk_level=contract.risk_level,
            autonomy_eligibility=contract.autonomy_eligibility,
            scope_support=contract.scope_support,
            idempotency_mode=contract.idempotency_mode,
            verification_mode=contract.verification_mode,
            required_permissions_json=contract.required_permissions.model_dump(mode="json"),
            input_schema_json=contract.input_schema_json,
            output_schema_json=contract.output_schema_json,
            timeout_retry_policy_json=contract.timeout_retry_policy.model_dump(mode="json"),
            dependencies_json=contract.dependencies_json.model_dump(mode="json"),
            approval_requirements_json=contract.approval_requirements.model_dump(mode="json"),
            audit_metadata_json=contract.audit_metadata_json.model_dump(mode="json"),
            ui_metadata_json=contract.ui_metadata_json,
            schema_hash=new_schema_hash,
            spec_hash=contract.compute_spec_hash(),
            created_by_user_id=actor_user_id,
        )
        self.repo.create_version(new_version)

        # Auto-disable and revert lifecycle to 'validated' requiring fresh Admin authorization
        definition.is_enabled = False
        if definition.lifecycle_status in {"enabled", "disabled", "authorized"}:
            definition.lifecycle_status = "validated"
        self.db.flush()

        audit_service.record_event(
            self.db,
            event_type="capability.schema_drift_detected",
            outcome="success",
            visibility_scope="admin_only",
            organization_id=definition.organization_id,
            store_id=definition.store_id,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            target_type="capability_definition",
            target_id=str(definition.id),
            details={
                "capability_key": definition.capability_key,
                "previous_schema_hash": latest.schema_hash,
                "new_schema_hash": new_schema_hash,
                "new_version_number": new_version.version_number,
            },
        )
        return CapabilityVersionRead.model_validate(new_version)

    def record_execution_success(
        self,
        definition_id: uuid.UUID,
        *,
        organization_id: uuid.UUID | None = None,
        store_id: uuid.UUID | None = None,
    ) -> CapabilityHealthRead:
        """Reset consecutive failures and mark capability healthy (row-locked)."""
        health = self.repo.get_or_create_health(
            definition_id,
            organization_id=organization_id,
            store_id=store_id,
            for_update=True,
        )
        prev_status = health.health_status
        now = datetime.now(UTC)
        health.health_status = "healthy"
        health.consecutive_failures = 0
        health.circuit_open_until = None
        health.last_checked_at = now
        health.last_success_at = now
        health.last_error_code = None
        self.db.flush()
        if prev_status != "healthy":
            audit_service.record_event(
                self.db,
                event_type="capability.health_changed",
                outcome="success",
                visibility_scope="admin_only",
                organization_id=organization_id,
                store_id=store_id,
                target_type="capability_definition",
                target_id=str(definition_id),
                details={"previous_status": prev_status, "new_status": "healthy"},
            )
        return CapabilityHealthRead.model_validate(health)

    def record_execution_failure(
        self,
        definition_id: uuid.UUID,
        *,
        error_code: str,
        organization_id: uuid.UUID | None = None,
        store_id: uuid.UUID | None = None,
        failure_threshold: int = DEFAULT_CIRCUIT_FAILURE_THRESHOLD,
        circuit_open_seconds: int = DEFAULT_CIRCUIT_OPEN_SECONDS,
    ) -> CapabilityHealthRead:
        """Increment consecutive failures and open circuit breaker at threshold (row-locked)."""
        health = self.repo.get_or_create_health(
            definition_id,
            organization_id=organization_id,
            store_id=store_id,
            for_update=True,
        )
        prev_status = health.health_status
        now = datetime.now(UTC)
        health.consecutive_failures += 1
        health.last_checked_at = now
        health.last_error_code = error_code[:64]
        if health.consecutive_failures >= failure_threshold:
            health.health_status = "circuit_open"
            health.circuit_open_until = now + timedelta(seconds=circuit_open_seconds)
        else:
            health.health_status = "degraded"
        self.db.flush()
        if prev_status != health.health_status:
            audit_service.record_event(
                self.db,
                event_type="capability.health_changed",
                outcome="failure",
                visibility_scope="admin_only",
                organization_id=organization_id,
                store_id=store_id,
                target_type="capability_definition",
                target_id=str(definition_id),
                details={
                    "previous_status": prev_status,
                    "new_status": health.health_status,
                    "consecutive_failures": health.consecutive_failures,
                    "error_code": health.last_error_code,
                },
            )
        return CapabilityHealthRead.model_validate(health)

    def mark_unavailable(
        self,
        definition_id: uuid.UUID,
        *,
        error_code: str = "UNAVAILABLE",
        organization_id: uuid.UUID | None = None,
        store_id: uuid.UUID | None = None,
    ) -> CapabilityHealthRead:
        """Mark a capability unavailable (e.g. removed from MCP tools/list) without deleting."""
        health = self.repo.get_or_create_health(
            definition_id,
            organization_id=organization_id,
            store_id=store_id,
            for_update=True,
        )
        prev_status = health.health_status
        health.health_status = "unavailable"
        health.last_checked_at = datetime.now(UTC)
        health.last_error_code = error_code[:64]
        self.db.flush()
        if prev_status != "unavailable":
            audit_service.record_event(
                self.db,
                event_type="capability.health_changed",
                outcome="failure",
                visibility_scope="admin_only",
                organization_id=organization_id,
                store_id=store_id,
                target_type="capability_definition",
                target_id=str(definition_id),
                details={
                    "previous_status": prev_status,
                    "new_status": "unavailable",
                    "error_code": health.last_error_code,
                },
            )
        return CapabilityHealthRead.model_validate(health)

    def _effective_health_status(self, health: CapabilityHealth | None) -> str:
        if health is None:
            return "healthy"
        if (
            health.health_status == "circuit_open"
            and health.circuit_open_until is not None
            and health.circuit_open_until <= datetime.now(UTC)
        ):
            return "degraded"
        return health.health_status

    def _resolve_effective_health(
        self,
        definition: CapabilityDefinition,
        health: CapabilityHealth | None,
    ) -> str:
        cap_health = self._effective_health_status(health)
        if cap_health in {"unavailable", "circuit_open"}:
            return cap_health
        if definition.capability_source == "mcp" and definition.mcp_tool_id is not None:
            tool = self.db.get(MCPTool, definition.mcp_tool_id)
            if tool is None or tool.validation_status != "valid":
                return "unavailable"
            server = self.db.get(MCPServer, tool.server_id)
            if server is None or not server.is_active or server.deleted_at is not None:
                return "unavailable"
            if server.health_status == "unreachable":
                return "unavailable"
            if server.health_status == "degraded":
                return "degraded"
        return cap_health

    def list_for_planner(
        self,
        *,
        organization_id: uuid.UUID,
        store_id: uuid.UUID | None,
        actor_role: str,
        department: str | None = None,
        capability_source: str | None = None,
        rw_classification: str | None = None,
        executable_only: bool = False,
    ) -> list[PlannerCapabilityItem]:
        """Return only enabled, published, healthy/degraded, RBAC- and scope-permitted items."""
        definitions = self.repo.list_definitions(
            organization_id=organization_id,
            store_id=store_id,
            include_global=True,
            department=department,
            capability_source=capability_source,
            enabled_only=True,
        )
        items: list[PlannerCapabilityItem] = []
        for definition in definitions:
            if executable_only and not is_capability_executable(
                definition.capability_source, definition.capability_key
            ):
                continue
            if definition.active_version_id is None:
                continue
            version = self.repo.get_version_by_id(definition.active_version_id)
            if version is None or version.version_status != "published":
                continue
            if rw_classification is not None and version.rw_classification != rw_classification:
                continue

            allowed_roles = version.required_permissions_json.get("roles", [])
            if actor_role not in allowed_roles:
                continue

            if version.scope_support == "store_required" and store_id is None:
                continue
            if version.scope_support == "org_only" and store_id is not None:
                continue

            health = self.repo.get_health(
                definition.id,
                organization_id=definition.organization_id,
                store_id=definition.store_id,
            )
            eff_health = self._resolve_effective_health(definition, health)
            if eff_health not in {"healthy", "degraded"}:
                continue

            is_mcp = definition.capability_source == "mcp"
            desc = (
                wrap_untrusted_mcp_description(definition.description)
                if is_mcp
                else definition.description
            )
            items.append(
                PlannerCapabilityItem(
                    definition_id=definition.id,
                    version_id=version.id,
                    capability_key=definition.capability_key,
                    name=definition.name,
                    description=desc,
                    is_untrusted_description=is_mcp,
                    capability_source=definition.capability_source,
                    department=definition.department,
                    category=definition.category,
                    rw_classification=version.rw_classification,
                    risk_level=version.risk_level,
                    autonomy_eligibility=version.autonomy_eligibility,
                    scope_support=version.scope_support,
                    idempotency_mode=version.idempotency_mode,
                    verification_mode=version.verification_mode,
                    input_schema_json=version.input_schema_json,
                    output_schema_json=version.output_schema_json,
                    health_status=eff_health,
                    spec_hash=version.spec_hash,
                )
            )
        return items

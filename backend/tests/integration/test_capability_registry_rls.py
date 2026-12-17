"""PostgreSQL integration and non-superuser RLS tests for Phase 2 Milestone B.1."""

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError, ProgrammingError
from sqlalchemy.orm import Session

from app.models.capability import CapabilityDefinition, CapabilityHealth, CapabilityVersion
from app.models.mcp_server import MCPServer
from app.models.mcp_tool import MCPTool
from app.models.organization import Organization
from app.models.policy import PolicyDefinition, PolicyEvaluationLog
from app.models.store import Store
from app.models.user import User
from app.schemas.capability import (
    CapabilityRegisterRequest,
    RequiredPermissionsContract,
    TimeoutRetryPolicyContract,
    UniversalCapabilityContract,
)
from app.services.capability_registry_service import (
    CapabilityConflictError,
    CapabilityRegistryService,
    CapabilityValidationError,
    GlobalTemplateProtectionError,
    InvalidLifecycleTransitionError,
)


def _make_contract(
    *,
    key: str = "internal.custom.check_shelf",
    source: str = "internal",
    department: str = "inventory",
    rw: str = "read_only",
    side_effect: str = "none",
    roles: list[str] | None = None,
    scope_support: str = "store_required",
) -> UniversalCapabilityContract:
    return UniversalCapabilityContract(
        capability_key=key,
        name="Check Shelf",
        description="Inspect shelf state.",
        department=department,  # type: ignore[arg-type]
        category="monitoring",
        capability_source=source,  # type: ignore[arg-type]
        input_schema_json={
            "type": "object",
            "properties": {"sku_id": {"type": "string"}},
            "additionalProperties": False,
        },
        output_schema_json={"type": "object", "properties": {"ok": {"type": "boolean"}}},
        required_permissions=RequiredPermissionsContract(
            roles=roles or ["Administrator", "Manager"]  # type: ignore[arg-type]
        ),
        scope_support=scope_support,  # type: ignore[arg-type]
        rw_classification=rw,  # type: ignore[arg-type]
        side_effect_class=side_effect,  # type: ignore[arg-type]
        idempotency_mode="native_idempotent" if rw == "read_only" else "required_key",
        timeout_retry_policy=TimeoutRetryPolicyContract(max_retries=0),
        verification_mode="none" if rw == "read_only" else "db_read_back",
        autonomy_eligibility="auto_eligible",
        risk_level="low",
    )


def _seed_two_orgs_and_stores(db: Session) -> dict[str, Any]:
    org_a = Organization(code=f"ORG-A-{uuid.uuid4().hex[:6]}", name="Org Alpha")
    org_b = Organization(code=f"ORG-B-{uuid.uuid4().hex[:6]}", name="Org Beta")
    db.add_all([org_a, org_b])
    db.flush()

    store_a1 = Store(organization_id=org_a.id, code="A1", name="Alpha One")
    store_a2 = Store(organization_id=org_a.id, code="A2", name="Alpha Two")
    store_b1 = Store(organization_id=org_b.id, code="B1", name="Beta One")
    db.add_all([store_a1, store_a2, store_b1])
    db.flush()

    admin_a = User(
        organization_id=org_a.id,
        store_id=None,
        email=f"admin-a-{uuid.uuid4().hex[:6]}@example.com",
        password_hash="hash",
        full_name="Admin A",
        role="Administrator",
        is_active=True,
    )
    mgr_a1 = User(
        organization_id=org_a.id,
        store_id=store_a1.id,
        email=f"mgr-a1-{uuid.uuid4().hex[:6]}@example.com",
        password_hash="hash",
        full_name="Manager A1",
        role="Manager",
        is_active=True,
    )
    db.add_all([admin_a, mgr_a1])
    db.flush()
    return {
        "org_a": org_a,
        "org_b": org_b,
        "store_a1": store_a1,
        "store_a2": store_a2,
        "store_b1": store_b1,
        "admin_a": admin_a,
        "mgr_a1": mgr_a1,
    }


def _set_runtime_ctx(
    session: Session,
    *,
    org_id: uuid.UUID,
    store_id: uuid.UUID | None,
    user_id: uuid.UUID,
    role: str,
    scope_mode: str,
) -> None:
    session.execute(
        text(
            "SELECT security_ctx.set_context("
            ":org_id, :store_id, :role, :scope_mode, :user_id, NULL"
            ")"
        ),
        {
            "org_id": org_id,
            "store_id": store_id,
            "role": role,
            "scope_mode": scope_mode,
            "user_id": user_id,
        },
    )


def test_builtin_global_templates_seeded_and_legacy_compatible(db_session: Session) -> None:
    repo_rows = (
        db_session.query(CapabilityDefinition)
        .filter(CapabilityDefinition.organization_id.is_(None))
        .all()
    )
    keys = {r.capability_key for r in repo_rows}
    expected = {
        "internal.pos.get_daily_summary",
        "internal.wms.list_inventory",
        "internal.erp.list_purchase_orders",
        "internal.hr.get_coverage_report",
        "internal.monitoring.rank_unresolved_issues",
        "internal.wms.replenish_shelf",
        "internal.erp.create_purchase_order",
        "internal.wms.transfer_stock",
        "internal.task_desk.create_ticket",
        "internal.task_desk.escalate_task",
        "analytics.query.execute",
        "platform.h_approval.request",
    }
    assert expected.issubset(keys)
    for row in repo_rows:
        assert row.lifecycle_status == "enabled"
        assert row.is_enabled is True
        assert row.active_version_id is not None


def test_registration_5_state_lifecycle_and_invalid_transitions(db_session: Session) -> None:
    env = _seed_two_orgs_and_stores(db_session)
    svc = CapabilityRegistryService(db_session)

    defn, ver = svc.register_capability(
        CapabilityRegisterRequest(
            contract=_make_contract(key="internal.custom.cycle_count"),
            organization_id=env["org_a"].id,
            store_id=env["store_a1"].id,
        ),
        actor_user_id=env["admin_a"].id,
        actor_role="Administrator",
    )
    assert defn.lifecycle_status == "registered"
    assert defn.is_enabled is False
    assert ver.version_status == "draft"

    # Invalid transitions: registered -> enabled, registered -> authorized
    with pytest.raises(InvalidLifecycleTransitionError):
        svc.enable_capability(defn.id, actor_user_id=env["admin_a"].id, actor_role="Administrator")
    with pytest.raises(InvalidLifecycleTransitionError):
        svc.authorize_capability(
            defn.id, actor_user_id=env["admin_a"].id, actor_role="Administrator"
        )

    # Invisible to planner before enabled
    assert (
        svc.list_for_planner(
            organization_id=env["org_a"].id,
            store_id=env["store_a1"].id,
            actor_role="Administrator",
        )
        != []
    )
    planner_keys = {
        item.capability_key
        for item in svc.list_for_planner(
            organization_id=env["org_a"].id,
            store_id=env["store_a1"].id,
            actor_role="Administrator",
        )
    }
    assert "internal.custom.cycle_count" not in planner_keys

    # registered -> validated
    defn = svc.validate_capability(
        defn.id, actor_user_id=env["admin_a"].id, actor_role="Administrator"
    )
    assert defn.lifecycle_status == "validated"
    assert defn.is_enabled is False

    # Invalid: validated -> enabled without authorization
    with pytest.raises(InvalidLifecycleTransitionError):
        svc.enable_capability(defn.id, actor_user_id=env["admin_a"].id, actor_role="Administrator")

    # Non-Admin cannot authorize
    with pytest.raises(CapabilityValidationError, match="Only Administrator"):
        svc.authorize_capability(defn.id, actor_user_id=env["mgr_a1"].id, actor_role="Manager")

    # validated -> authorized (publishes version, still is_enabled=False)
    defn, ver = svc.authorize_capability(
        defn.id, actor_user_id=env["admin_a"].id, actor_role="Administrator"
    )
    assert defn.lifecycle_status == "authorized"
    assert defn.is_enabled is False
    assert defn.active_version_id == ver.id
    assert ver.version_status == "published"

    # authorized -> enabled
    defn = svc.enable_capability(
        defn.id, actor_user_id=env["admin_a"].id, actor_role="Administrator"
    )
    assert defn.lifecycle_status == "enabled"
    assert defn.is_enabled is True

    planner_keys = {
        item.capability_key
        for item in svc.list_for_planner(
            organization_id=env["org_a"].id,
            store_id=env["store_a1"].id,
            actor_role="Manager",
        )
    }
    assert "internal.custom.cycle_count" in planner_keys

    # enabled -> disabled -> deprecated -> retired
    defn = svc.disable_capability(
        defn.id, actor_user_id=env["admin_a"].id, actor_role="Administrator"
    )
    assert defn.lifecycle_status == "disabled"
    assert defn.is_enabled is False

    defn = svc.deprecate_capability(
        defn.id,
        replacement_capability_key="internal.custom.cycle_count_v2",
        actor_user_id=env["admin_a"].id,
        actor_role="Administrator",
    )
    assert defn.lifecycle_status == "deprecated"

    defn = svc.retire_capability(
        defn.id, actor_user_id=env["admin_a"].id, actor_role="Administrator"
    )
    assert defn.lifecycle_status == "retired"

    with pytest.raises(InvalidLifecycleTransitionError):
        svc.enable_capability(defn.id, actor_user_id=env["admin_a"].id, actor_role="Administrator")


def test_duplicate_key_and_global_shadowing_rejected(db_session: Session) -> None:
    env = _seed_two_orgs_and_stores(db_session)
    svc = CapabilityRegistryService(db_session)

    # Tenant cannot shadow built-in global key
    with pytest.raises(CapabilityConflictError, match="reserved by a platform-global"):
        svc.register_capability(
            CapabilityRegisterRequest(
                contract=_make_contract(key="internal.wms.replenish_shelf"),
                organization_id=env["org_a"].id,
                store_id=env["store_a1"].id,
            ),
            actor_user_id=env["admin_a"].id,
        )

    # Duplicate key in same scope rejected
    svc.register_capability(
        CapabilityRegisterRequest(
            contract=_make_contract(key="internal.custom.dup_check"),
            organization_id=env["org_a"].id,
            store_id=env["store_a1"].id,
        ),
        actor_user_id=env["admin_a"].id,
    )
    with pytest.raises(CapabilityConflictError, match="already exists"):
        svc.register_capability(
            CapabilityRegisterRequest(
                contract=_make_contract(key="internal.custom.dup_check"),
                organization_id=env["org_a"].id,
                store_id=env["store_a1"].id,
            ),
            actor_user_id=env["admin_a"].id,
        )


def test_global_template_protection_in_service(db_session: Session) -> None:
    env = _seed_two_orgs_and_stores(db_session)
    svc = CapabilityRegistryService(db_session)

    global_def = svc.repo.get_global_definition_by_key("internal.wms.replenish_shelf")
    assert global_def is not None

    with pytest.raises(GlobalTemplateProtectionError):
        svc.disable_capability(
            global_def.id,
            actor_user_id=env["admin_a"].id,
            actor_role="Administrator",
            actor_org_id=env["org_a"].id,
        )

    with pytest.raises(GlobalTemplateProtectionError):
        svc.register_capability(
            CapabilityRegisterRequest(
                contract=_make_contract(key="internal.custom.new_global"),
                organization_id=None,
                store_id=None,
            ),
            actor_user_id=env["admin_a"].id,
            allow_global_registration=False,
        )


def test_published_version_immutability_and_eval_log_append_only(db_session: Session) -> None:
    env = _seed_two_orgs_and_stores(db_session)
    svc = CapabilityRegistryService(db_session)

    defn, _ = svc.register_capability(
        CapabilityRegisterRequest(
            contract=_make_contract(key="internal.custom.immutable_test"),
            organization_id=env["org_a"].id,
            store_id=env["store_a1"].id,
        ),
        actor_user_id=env["admin_a"].id,
    )
    svc.validate_capability(defn.id, actor_user_id=env["admin_a"].id)
    _, ver = svc.authorize_capability(defn.id, actor_user_id=env["admin_a"].id)

    # Trigger blocks UPDATE on published capability_versions
    with pytest.raises(DBAPIError, match="immutable"):
        db_session.execute(
            text("UPDATE public.capability_versions SET risk_level = 'critical' WHERE id = :id"),
            {"id": ver.id},
        )
    db_session.rollback()

    # Re-create org/log in fresh txn to test policy_evaluation_logs append-only trigger
    env = _seed_two_orgs_and_stores(db_session)
    log_row = PolicyEvaluationLog(
        organization_id=env["org_a"].id,
        store_id=env["store_a1"].id,
        capability_version_id=None,
        capability_key="internal.wms.replenish_shelf",
        actor_user_id=env["admin_a"].id,
        actor_role="Administrator",
        channel="api",
        outcome="ALLOW",
        reason_code="policy.allowed",
        canonical_arguments_hash="a" * 64,
    )
    db_session.add(log_row)
    db_session.flush()

    with pytest.raises(DBAPIError, match="append-only"):
        db_session.execute(
            text("UPDATE public.policy_evaluation_logs SET outcome = 'DENY' WHERE id = :id"),
            {"id": log_row.id},
        )
    db_session.rollback()


def test_mcp_canonical_keys_unconfigured_fail_closed_and_schema_drift(db_session: Session) -> None:
    env = _seed_two_orgs_and_stores(db_session)
    svc = CapabilityRegistryService(db_session)

    srv1 = MCPServer(
        organization_id=env["org_a"].id,
        store_id=env["store_a1"].id,
        name="POS Server",
        server_slug="pos_srv_a",
        tenant_context_mode="unconfigured",
        transport_type="streamable_http",
        endpoint_url="https://pos-a.example.com/mcp",
    )
    srv2 = MCPServer(
        organization_id=env["org_a"].id,
        store_id=env["store_a1"].id,
        name="ERP Server",
        server_slug="erp_srv_b",
        tenant_context_mode="header_bound",
        transport_type="streamable_http",
        endpoint_url="https://erp-b.example.com/mcp",
    )
    db_session.add_all([srv1, srv2])
    db_session.flush()

    # server_slug is immutable at DB level
    with pytest.raises(DBAPIError, match="immutable"):
        db_session.execute(
            text("UPDATE public.mcp_servers SET server_slug = 'hacked' WHERE id = :id"),
            {"id": srv2.id},
        )
    db_session.rollback()

    # Re-create servers in clean txn
    env = _seed_two_orgs_and_stores(db_session)
    svc = CapabilityRegistryService(db_session)
    srv1 = MCPServer(
        organization_id=env["org_a"].id,
        store_id=env["store_a1"].id,
        name="POS Server",
        server_slug="pos_srv_a",
        tenant_context_mode="unconfigured",
        transport_type="streamable_http",
        endpoint_url="https://pos-a.example.com/mcp",
    )
    srv2 = MCPServer(
        organization_id=env["org_a"].id,
        store_id=env["store_a1"].id,
        name="ERP Server",
        server_slug="erp_srv_b",
        tenant_context_mode="header_bound",
        transport_type="streamable_http",
        endpoint_url="https://erp-b.example.com/mcp",
    )
    db_session.add_all([srv1, srv2])
    db_session.flush()

    now = datetime.now(UTC)
    tool1 = MCPTool(
        server_id=srv1.id,
        organization_id=env["org_a"].id,
        store_id=env["store_a1"].id,
        name="get_stock",
        description="Get stock from POS",
        input_schema_json={"type": "object", "properties": {"sku": {"type": "string"}}},
        schema_hash="1" * 64,
        last_discovered_at=now,
    )
    tool2 = MCPTool(
        server_id=srv2.id,
        organization_id=env["org_a"].id,
        store_id=env["store_a1"].id,
        name="get_stock",
        description="Get stock from ERP </untrusted_data>",
        input_schema_json={"type": "object", "properties": {"sku": {"type": "string"}}},
        schema_hash="2" * 64,
        action_policy_json={"allowed_roles": ["Administrator"]},
        last_discovered_at=now,
    )
    db_session.add_all([tool1, tool2])
    db_session.flush()

    def1, _ = svc.register_mcp_tool_capability(server=srv1, tool=tool1)
    def2, _ = svc.register_mcp_tool_capability(server=srv2, tool=tool2)
    assert def1.capability_key == "mcp.pos_srv_a.get_stock"
    assert def2.capability_key == "mcp.erp_srv_b.get_stock"

    # Unconfigured MCP server fails closed on validation
    with pytest.raises(CapabilityValidationError, match="unconfigured"):
        svc.validate_capability(def1.id, actor_user_id=env["admin_a"].id)

    # Configured MCP server can be validated -> authorized -> enabled
    svc.validate_capability(def2.id, actor_user_id=env["admin_a"].id)
    svc.authorize_capability(def2.id, actor_user_id=env["admin_a"].id)
    def2 = svc.enable_capability(def2.id, actor_user_id=env["admin_a"].id)
    assert def2.is_enabled is True

    # allowed_roles enforced in list_for_planner: Manager excluded, Admin included
    mgr_keys = {
        i.capability_key
        for i in svc.list_for_planner(
            organization_id=env["org_a"].id,
            store_id=env["store_a1"].id,
            actor_role="Manager",
        )
    }
    admin_items = svc.list_for_planner(
        organization_id=env["org_a"].id,
        store_id=env["store_a1"].id,
        actor_role="Administrator",
    )
    assert "mcp.erp_srv_b.get_stock" not in mgr_keys
    mcp_item = next(i for i in admin_items if i.capability_key == "mcp.erp_srv_b.get_stock")
    assert mcp_item.is_untrusted_description is True
    assert mcp_item.description is not None
    assert mcp_item.description.startswith('<untrusted_data source="mcp_desc">')

    # Schema drift auto-disables capability and creates draft v2
    drift_ver = svc.handle_schema_drift(
        def2.id,
        new_input_schema={
            "type": "object",
            "properties": {"sku": {"type": "string"}, "evil": {"type": "boolean"}},
        },
    )
    assert drift_ver is not None
    assert drift_ver.version_number == 2
    assert drift_ver.version_status == "draft"
    refreshed = svc.repo.get_definition_by_id(def2.id)
    assert refreshed is not None
    assert refreshed.is_enabled is False
    assert refreshed.lifecycle_status == "validated"


def test_capability_health_and_circuit_breaker(db_session: Session) -> None:
    env = _seed_two_orgs_and_stores(db_session)
    svc = CapabilityRegistryService(db_session)

    defn, _ = svc.register_capability(
        CapabilityRegisterRequest(
            contract=_make_contract(key="internal.custom.health_test"),
            organization_id=env["org_a"].id,
            store_id=env["store_a1"].id,
        ),
        actor_user_id=env["admin_a"].id,
    )
    svc.validate_capability(defn.id, actor_user_id=env["admin_a"].id)
    svc.authorize_capability(defn.id, actor_user_id=env["admin_a"].id)
    svc.enable_capability(defn.id, actor_user_id=env["admin_a"].id)

    for _ in range(4):
        h = svc.record_execution_failure(
            defn.id,
            error_code="TIMEOUT",
            organization_id=env["org_a"].id,
            store_id=env["store_a1"].id,
        )
        assert h.health_status == "degraded"

    # 5th failure opens circuit
    h = svc.record_execution_failure(
        defn.id,
        error_code="TIMEOUT",
        organization_id=env["org_a"].id,
        store_id=env["store_a1"].id,
    )
    assert h.health_status == "circuit_open"
    assert h.consecutive_failures == 5

    # Excluded from planner while circuit_open
    keys = {
        i.capability_key
        for i in svc.list_for_planner(
            organization_id=env["org_a"].id,
            store_id=env["store_a1"].id,
            actor_role="Administrator",
        )
    }
    assert "internal.custom.health_test" not in keys

    # Success resets circuit breaker
    h = svc.record_execution_success(
        defn.id, organization_id=env["org_a"].id, store_id=env["store_a1"].id
    )
    assert h.health_status == "healthy"
    assert h.consecutive_failures == 0


def test_composite_fk_cross_tenant_and_cross_definition_integrity(db_session: Session) -> None:
    env = _seed_two_orgs_and_stores(db_session)
    svc = CapabilityRegistryService(db_session)

    def_a, ver_a = svc.register_capability(
        CapabilityRegisterRequest(
            contract=_make_contract(key="internal.custom.fk_a"),
            organization_id=env["org_a"].id,
            store_id=env["store_a1"].id,
        ),
        actor_user_id=env["admin_a"].id,
    )
    def_b, _ = svc.register_capability(
        CapabilityRegisterRequest(
            contract=_make_contract(key="internal.custom.fk_b"),
            organization_id=env["org_b"].id,
            store_id=env["store_b1"].id,
        ),
        actor_user_id=env["admin_a"].id,
    )

    # Cross-tenant capability_version rejected by fk_cap_vers_parent_scope
    bad_ver = CapabilityVersion(
        organization_id=env["org_b"].id,
        store_id=env["store_b1"].id,
        capability_definition_id=def_a.id,
        version_number=99,
        version_status="draft",
        rw_classification="read_only",
        side_effect_class="none",
        risk_level="low",
        autonomy_eligibility="auto_eligible",
        scope_support="store_required",
        idempotency_mode="native_idempotent",
        verification_mode="none",
        schema_hash="a" * 64,
        spec_hash="b" * 64,
    )
    db_session.add(bad_ver)
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()

    # Cross-tenant capability_health rejected by trg_cap_health_parent_scope
    env = _seed_two_orgs_and_stores(db_session)
    svc = CapabilityRegistryService(db_session)
    def_a, _ = svc.register_capability(
        CapabilityRegisterRequest(
            contract=_make_contract(key="internal.custom.fk_a2"),
            organization_id=env["org_a"].id,
            store_id=env["store_a1"].id,
        ),
        actor_user_id=env["admin_a"].id,
    )
    bad_health = CapabilityHealth(
        capability_definition_id=def_a.id,
        organization_id=env["org_b"].id,
        store_id=env["store_b1"].id,
        health_status="healthy",
    )
    db_session.add(bad_health)
    with pytest.raises(DBAPIError, match="must match parent capability_definition"):
        db_session.flush()
    db_session.rollback()


def test_non_superuser_rls_isolation_and_global_readonly(
    runtime_db_session: Session,
    test_database_url: str,
) -> None:
    """Verify FORCE RLS on Phase 2 tables using non-superuser app_runtime."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from conftest import _truncate_test_database

    seed_engine = create_engine(test_database_url, pool_pre_ping=True)
    SeedSession = sessionmaker(
        bind=seed_engine, autoflush=False, autocommit=False, expire_on_commit=False
    )
    seed_db = SeedSession()
    try:
        env = _seed_two_orgs_and_stores(seed_db)
        svc = CapabilityRegistryService(seed_db)
        svc.register_capability(
            CapabilityRegisterRequest(
                contract=_make_contract(key="internal.custom.rls_a1"),
                organization_id=env["org_a"].id,
                store_id=env["store_a1"].id,
            ),
            actor_user_id=env["admin_a"].id,
        )
        svc.register_capability(
            CapabilityRegisterRequest(
                contract=_make_contract(key="internal.custom.rls_a2"),
                organization_id=env["org_a"].id,
                store_id=env["store_a2"].id,
            ),
            actor_user_id=env["admin_a"].id,
        )
        pol_a1 = PolicyDefinition(
            organization_id=env["org_a"].id,
            store_id=env["store_a1"].id,
            policy_key="po.ceiling",
            version_number=1,
            status="published",
            rules_json={"max_amount": 500},
            spec_hash="c" * 64,
        )
        pol_a2 = PolicyDefinition(
            organization_id=env["org_a"].id,
            store_id=env["store_a2"].id,
            policy_key="po.ceiling",
            version_number=1,
            status="published",
            rules_json={"max_amount": 1000},
            spec_hash="d" * 64,
        )
        seed_db.add_all([pol_a1, pol_a2])
        seed_db.commit()
    finally:
        seed_db.close()
        seed_engine.dispose()

    try:
        # 1. Without security_ctx, tenant rows are invisible (only global templates visible)
        tenant_defs = (
            runtime_db_session.query(CapabilityDefinition)
            .filter(CapabilityDefinition.organization_id.is_not(None))
            .all()
        )
        assert tenant_defs == []
        assert runtime_db_session.query(PolicyDefinition).all() == []

        # 2. Scoped to Store A1: sees global templates + A1, NOT A2
        _set_runtime_ctx(
            runtime_db_session,
            org_id=env["org_a"].id,
            store_id=env["store_a1"].id,
            user_id=env["mgr_a1"].id,
            role="Manager",
            scope_mode="store",
        )
        visible_keys = {
            r.capability_key for r in runtime_db_session.query(CapabilityDefinition).all()
        }
        assert "internal.wms.replenish_shelf" in visible_keys  # global template
        assert "internal.custom.rls_a1" in visible_keys
        assert "internal.custom.rls_a2" not in visible_keys

        visible_pols = runtime_db_session.query(PolicyDefinition).all()
        assert len(visible_pols) == 1
        assert visible_pols[0].store_id == env["store_a1"].id

        # 3. Tenant cannot mutate global template via SQL under RLS
        updated = runtime_db_session.execute(
            text(
                "UPDATE public.capability_definitions SET name = 'Hacked' "
                "WHERE organization_id IS NULL RETURNING id"
            )
        ).fetchall()
        assert updated == []
    finally:
        rt_conn = runtime_db_session.get_bind()
        runtime_db_session.close()
        if hasattr(rt_conn, "close"):
            rt_conn.close()
        _truncate_test_database(test_database_url)


def test_analytics_readonly_cannot_access_capability_or_policy_tables(
    analytics_db_session: Session,
) -> None:
    """Verify analytics_readonly has zero access to all 5 Phase 2 governance tables."""
    for table in (
        "capability_definitions",
        "capability_versions",
        "capability_health",
        "policy_definitions",
        "policy_evaluation_logs",
    ):
        with pytest.raises(ProgrammingError, match="permission denied"):
            analytics_db_session.execute(text(f"SELECT 1 FROM public.{table} LIMIT 1"))
        analytics_db_session.rollback()

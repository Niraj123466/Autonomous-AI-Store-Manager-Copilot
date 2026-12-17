"""PostgreSQL integration tests for PolicyEngine, FinancialResolver, and RLS."""

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError, ProgrammingError
from sqlalchemy.orm import Session, sessionmaker

from app.models.audit_log import AuditLog
from app.models.autonomous_execution import AutonomousExecutionState
from app.models.erp import PurchaseOrder, Supplier
from app.models.organization import Organization
from app.models.policy import PolicyEvaluationLog
from app.models.simulation import SimulatedClock
from app.models.sku import SKU
from app.models.store import Store
from app.models.user import User
from app.repositories.capability_repository import CapabilityRepository
from app.schemas.policy import PolicyActorContext, PolicyScopeContext
from app.services.financial_resolver import FinancialResolver
from app.services.policy_context_builder import PolicyContextBuilder
from app.services.policy_engine import PolicyEngine


def _seed_store_and_sku(db: Session) -> dict[str, Any]:
    org = Organization(code=f"PE-{uuid.uuid4().hex[:6]}", name="Policy Org")
    db.add(org)
    db.flush()
    store = Store(organization_id=org.id, code="PS1", name="Policy Store 1", timezone="UTC")
    db.add(store)
    db.flush()
    mgr = User(
        organization_id=org.id,
        store_id=store.id,
        email=f"pe-mgr-{uuid.uuid4().hex[:6]}@example.com",
        password_hash="hash",
        full_name="Policy Manager",
        role="Manager",
        is_active=True,
    )
    db.add(mgr)
    db.flush()
    sku = SKU(
        store_id=store.id,
        sku_code=f"SKU-{uuid.uuid4().hex[:6]}",
        name="Organic Milk",
        category="dairy",
        unit_price=Decimal("4.50"),
        reorder_level=10,
    )
    db.add(sku)
    db.flush()
    supplier = Supplier(
        store_id=store.id,
        supplier_code=f"SUP-{uuid.uuid4().hex[:6]}",
        name="Dairy Co",
        lead_time_days=2,
    )
    db.add(supplier)
    db.flush()
    po = PurchaseOrder(
        store_id=store.id,
        po_number=f"PO-{uuid.uuid4().hex[:6]}",
        supplier_id=supplier.id,
        sku_id=sku.id,
        ordered_quantity=20,
        unit_cost=Decimal("2.25"),
        status="received",
        ordered_at=datetime(2026, 12, 15, 10, 0, tzinfo=UTC),
        expected_delivery_at=datetime(2026, 12, 17, 10, 0, tzinfo=UTC),
        updated_at=datetime(2026, 12, 17, 10, 0, tzinfo=UTC),
    )
    db.add(po)
    db.flush()
    return {"org": org, "store": store, "mgr": mgr, "sku": sku, "supplier": supplier, "po": po}


def test_financial_resolver_authoritative_cost_vs_price(db_session: Session) -> None:
    env = _seed_store_and_sku(db_session)
    resolver = FinancialResolver(db_session)
    now = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)

    # AUT-12 purchase order uses purchase_orders.unit_cost (2.25 * 10 = 22.50), ignoring LLM price
    res_po = resolver.resolve(
        capability_key="internal.erp.create_purchase_order",
        department="procurement_suppliers",
        rw_classification="write",
        side_effect_class="financial_commitment",
        store_id=env["store"].id,
        validated_arguments={"sku_id": str(env["sku"].id), "quantity": 10, "unit_price": 0.01},
        evaluated_at_utc=now,
    )
    assert res_po.valuation_basis == "purchase_cost"
    assert res_po.resolved_amount == 22.50
    assert res_po.authoritative_source == f"purchase_orders:{env['po'].id}"

    # Inventory/retail uses skus.unit_price (4.50 * 10 = 45.00)
    res_retail = resolver.resolve(
        capability_key="internal.wms.replenish_shelf",
        department="inventory",
        rw_classification="write",
        side_effect_class="internal_reversible",
        store_id=env["store"].id,
        validated_arguments={"sku_id": str(env["sku"].id), "quantity": 10},
        evaluated_at_utc=now,
    )
    assert res_retail.valuation_basis == "selling_price"
    assert res_retail.resolved_amount == 45.00

    # Missing PO for another SKU -> unresolved
    res_missing = resolver.resolve(
        capability_key="internal.erp.create_purchase_order",
        department="procurement_suppliers",
        rw_classification="write",
        side_effect_class="financial_commitment",
        store_id=env["store"].id,
        validated_arguments={"sku_id": str(uuid.uuid4()), "quantity": 10},
        evaluated_at_utc=now,
    )
    assert res_missing.valuation_basis == "unresolved"
    assert res_missing.resolved_amount is None


def test_policy_context_builder_evaluate_and_append_only_log(db_session: Session) -> None:
    env = _seed_store_and_sku(db_session)
    cap_repo = CapabilityRepository(db_session)
    aut12 = cap_repo.get_global_definition_by_key("internal.erp.create_purchase_order")
    assert aut12 is not None

    # Set simulated clock and autonomous pause fence
    db_session.add(
        SimulatedClock(
            store_id=env["store"].id,
            current_sim_time=datetime(2026, 12, 20, 10, 0, tzinfo=UTC),
            timezone="UTC",
        )
    )
    db_session.add(
        AutonomousExecutionState(
            organization_id=env["org"].id,
            store_id=env["store"].id,
            status="active",
        )
    )
    db_session.flush()

    builder = PolicyContextBuilder(db_session)
    req = builder.build_request(
        actor=PolicyActorContext(user_id=env["mgr"].id, role="Manager"),
        scope=PolicyScopeContext(
            organization_id=env["org"].id, store_id=env["store"].id, scope_mode="store"
        ),
        channel="copilot",
        capability_definition_id=aut12.id,
        validated_arguments={
            "sku_id": str(env["sku"].id),
            "supplier_id": str(env["supplier"].id),
            "quantity": 10,
        },
    )
    decision, log_read = PolicyEngine.evaluate_and_log(db_session, req)
    assert decision.outcome == "REQUIRE_APPROVAL"
    assert decision.requires_h_approval is True
    assert log_read.outcome == "REQUIRE_APPROVAL"
    assert log_read.financial_evidence_json["resolved_amount"] == 22.50

    # AuditLog recorded
    audit_row = (
        db_session.query(AuditLog)
        .filter(AuditLog.event_type == "policy.approval_required")
        .first()
    )
    assert audit_row is not None

    # Append-only trigger blocks UPDATE on policy_evaluation_logs
    with pytest.raises(DBAPIError, match="append-only"):
        db_session.execute(
            text("UPDATE public.policy_evaluation_logs SET outcome = 'ALLOW' WHERE id = :id"),
            {"id": log_read.id},
        )
    db_session.rollback()


def test_policy_evaluation_logs_rls_and_analytics_isolation(
    runtime_db_session: Session,
    analytics_db_session: Session,
    test_database_url: str,
) -> None:
    from conftest import _truncate_test_database

    seed_engine = create_engine(test_database_url, pool_pre_ping=True)
    SeedSession = sessionmaker(
        bind=seed_engine, autoflush=False, autocommit=False, expire_on_commit=False
    )
    seed_db = SeedSession()
    try:
        env = _seed_store_and_sku(seed_db)
        store2 = Store(organization_id=env["org"].id, code="PS2", name="Policy Store 2")
        seed_db.add(store2)
        seed_db.flush()

        log1 = PolicyEvaluationLog(
            organization_id=env["org"].id,
            store_id=env["store"].id,
            capability_key="internal.wms.replenish_shelf",
            actor_user_id=env["mgr"].id,
            actor_role="Manager",
            channel="api",
            outcome="ALLOW",
            reason_code="POLICY_ALLOWED",
            canonical_arguments_hash="a" * 64,
        )
        log2 = PolicyEvaluationLog(
            organization_id=env["org"].id,
            store_id=store2.id,
            capability_key="internal.wms.replenish_shelf",
            actor_user_id=env["mgr"].id,
            actor_role="Manager",
            channel="api",
            outcome="DENY",
            reason_code="RBAC_FORBIDDEN",
            canonical_arguments_hash="b" * 64,
        )
        seed_db.add_all([log1, log2])
        seed_db.commit()
    finally:
        seed_db.close()
        seed_engine.dispose()

    try:
        # Without context -> 0 rows
        assert runtime_db_session.query(PolicyEvaluationLog).all() == []

        # Scoped to Store 1 -> sees only log1
        runtime_db_session.execute(
            text(
                "SELECT security_ctx.set_context(:o, :s, :r, 'store', :u, NULL)"
            ),
            {
                "o": env["org"].id,
                "s": env["store"].id,
                "r": "Manager",
                "u": env["mgr"].id,
            },
        )
        visible = runtime_db_session.query(PolicyEvaluationLog).all()
        assert len(visible) == 1
        assert visible[0].store_id == env["store"].id

        # analytics_readonly denied
        with pytest.raises(ProgrammingError, match="permission denied"):
            analytics_db_session.execute(
                text("SELECT 1 FROM public.policy_evaluation_logs LIMIT 1")
            )
        analytics_db_session.rollback()
    finally:
        rt_conn = runtime_db_session.get_bind()
        runtime_db_session.close()
        if hasattr(rt_conn, "close"):
            rt_conn.close()
        _truncate_test_database(test_database_url)

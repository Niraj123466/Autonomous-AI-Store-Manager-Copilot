"""PostgreSQL integration, RLS, and worker security tests for Phase 3 C.2."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError, IntegrityError, ProgrammingError
from sqlalchemy.orm import Session, sessionmaker

from app.db import security_context
from app.models.activity import ActivityDefinition, ActivityVersion
from app.models.autonomous_execution import AutonomousExecutionState
from app.models.capability import CapabilityDefinition, CapabilityVersion
from app.models.h_approval_request import HApprovalRequest
from app.models.organization import Organization
from app.models.store import Store
from app.models.user import User
from app.models.workflow import (
    GeneratedArtifact,
    WorkflowDefinition,
    WorkflowExecution,
    WorkflowExecutionStep,
    WorkflowTrigger,
)
from app.repositories.workflow_repository import WorkflowRepository
from conftest import _truncate_test_database


def _seed_two_orgs(db: Session) -> dict[str, Any]:
    org_a = Organization(code=f"WF-A-{uuid.uuid4().hex[:6]}", name="Org Alpha")
    org_b = Organization(code=f"WF-B-{uuid.uuid4().hex[:6]}", name="Org Beta")
    db.add_all([org_a, org_b])
    db.flush()

    store_a1 = Store(organization_id=org_a.id, code="A1", name="Alpha One")
    store_a2 = Store(organization_id=org_a.id, code="A2", name="Alpha Two")
    store_b1 = Store(organization_id=org_b.id, code="B1", name="Beta One")
    db.add_all([store_a1, store_a2, store_b1])
    db.flush()

    user_a = User(
        organization_id=org_a.id,
        store_id=store_a1.id,
        email=f"mgr-a1-{uuid.uuid4().hex[:6]}@example.com",
        password_hash="hash",
        full_name="Manager A1",
        role="Manager",
        is_active=True,
    )
    user_b = User(
        organization_id=org_b.id,
        store_id=store_b1.id,
        email=f"mgr-b1-{uuid.uuid4().hex[:6]}@example.com",
        password_hash="hash",
        full_name="Manager B1",
        role="Manager",
        is_active=True,
    )
    db.add_all([user_a, user_b])
    db.flush()

    act_a = ActivityDefinition(
        organization_id=org_a.id,
        store_id=store_a1.id,
        activity_code=f"act-{uuid.uuid4().hex[:6]}",
        name="Test Activity A",
        department="inventory",
        activity_kind="autonomous",
        creation_source="visual_builder",
        status="published",
    )
    db.add(act_a)
    db.flush()

    act_ver_a = ActivityVersion(
        organization_id=org_a.id,
        store_id=store_a1.id,
        activity_definition_id=act_a.id,
        version_number=1,
        version_status="published",
        autonomy_tier="auto_execute",
        spec_json={"steps": []},
        spec_hash="a" * 64,
    )
    db.add(act_ver_a)
    db.flush()

    return {
        "org_a": org_a,
        "org_b": org_b,
        "store_a1": store_a1,
        "store_a2": store_a2,
        "store_b1": store_b1,
        "user_a": user_a,
        "user_b": user_b,
        "act_a": act_a,
        "act_ver_a": act_ver_a,
    }


def _make_wf_def(
    *,
    org_id: uuid.UUID | None,
    store_id: uuid.UUID | None,
    key: str = "wf_test",
    version: int = 1,
    status: str = "draft",
    activity_version_id: uuid.UUID | None = None,
    max_parallel: int = 4,
) -> WorkflowDefinition:
    return WorkflowDefinition(
        organization_id=org_id,
        store_id=store_id,
        workflow_key=key,
        version_number=version,
        activity_version_id=activity_version_id,
        status=status,
        steps_spec_json=[{"step_key": "step_1", "step_type": "condition", "depends_on": []}],
        retry_policy_json={"max_retries": 2},
        max_parallel_steps=max_parallel,
        spec_hash="b" * 64,
    )


def test_workflow_constraints_and_version_uniqueness(db_session: Session) -> None:
    seed = _seed_two_orgs(db_session)
    repo = WorkflowRepository(db_session)

    wf1 = _make_wf_def(
        org_id=seed["org_a"].id,
        store_id=seed["store_a1"].id,
        key="wf_replenish",
        version=1,
        activity_version_id=seed["act_ver_a"].id,
    )
    repo.create_definition(wf1)

    # Duplicate (org, store, key, version) must fail
    wf_dup = _make_wf_def(
        org_id=seed["org_a"].id,
        store_id=seed["store_a1"].id,
        key="wf_replenish",
        version=1,
    )
    with pytest.raises(IntegrityError):
        repo.create_definition(wf_dup)
    db_session.rollback()

    # Invalid max_parallel_steps must fail CHECK
    seed = _seed_two_orgs(db_session)
    repo = WorkflowRepository(db_session)
    wf_bad_parallel = _make_wf_def(
        org_id=seed["org_a"].id,
        store_id=seed["store_a1"].id,
        key="wf_bad",
        version=1,
        max_parallel=99,
    )
    with pytest.raises(IntegrityError):
        repo.create_definition(wf_bad_parallel)
    db_session.rollback()


def test_published_workflow_content_immutability(db_session: Session) -> None:
    seed = _seed_two_orgs(db_session)
    repo = WorkflowRepository(db_session)

    wf = _make_wf_def(
        org_id=seed["org_a"].id,
        store_id=seed["store_a1"].id,
        key="wf_immutable",
        version=1,
        status="published",
        activity_version_id=seed["act_ver_a"].id,
    )
    repo.create_definition(wf)

    # Updating DAG content on published workflow must fail trigger
    wf.steps_spec_json = [{"step_key": "tampered", "step_type": "condition"}]
    with pytest.raises(DBAPIError):
        db_session.flush()
    db_session.rollback()

    # Re-create and test that disabling/archiving without content change succeeds
    seed = _seed_two_orgs(db_session)
    repo = WorkflowRepository(db_session)
    wf2 = _make_wf_def(
        org_id=seed["org_a"].id,
        store_id=seed["store_a1"].id,
        key="wf_retire",
        version=1,
        status="published",
    )
    repo.create_definition(wf2)
    wf2.status = "disabled"
    db_session.flush()
    assert wf2.status == "disabled"

    # Deleting non-draft workflow must fail trigger
    db_session.delete(wf2)
    with pytest.raises(DBAPIError):
        db_session.flush()
    db_session.rollback()


def test_tenant_store_composite_fk_enforcement(db_session: Session) -> None:
    seed = _seed_two_orgs(db_session)
    repo = WorkflowRepository(db_session)

    # Cross-org store_id (org_a + store_b1) must fail composite FK
    bad_wf = _make_wf_def(
        org_id=seed["org_a"].id,
        store_id=seed["store_b1"].id,
        key="wf_cross",
        version=1,
    )
    with pytest.raises(IntegrityError):
        repo.create_definition(bad_wf)
    db_session.rollback()


def test_trigger_constraints_and_step_snapshot_and_h_approval_link(db_session: Session) -> None:
    seed = _seed_two_orgs(db_session)
    repo = WorkflowRepository(db_session)

    # Schedule trigger without cron must fail
    bad_trig = WorkflowTrigger(
        organization_id=seed["org_a"].id,
        store_id=seed["store_a1"].id,
        activity_definition_id=seed["act_a"].id,
        trigger_type="schedule",
        schedule_cron=None,
    )
    with pytest.raises(IntegrityError):
        repo.create_trigger(bad_trig)
    db_session.rollback()

    seed = _seed_two_orgs(db_session)
    repo = WorkflowRepository(db_session)
    wf = _make_wf_def(
        org_id=seed["org_a"].id,
        store_id=seed["store_a1"].id,
        key="wf_exec_test",
        version=1,
        status="published",
        activity_version_id=seed["act_ver_a"].id,
    )
    repo.create_definition(wf)

    trig = WorkflowTrigger(
        organization_id=seed["org_a"].id,
        store_id=seed["store_a1"].id,
        activity_definition_id=seed["act_a"].id,
        workflow_definition_id=wf.id,
        trigger_type="schedule",
        schedule_cron="0 6 * * *",
    )
    repo.create_trigger(trig)

    exe = WorkflowExecution(
        organization_id=seed["org_a"].id,
        store_id=seed["store_a1"].id,
        activity_definition_id=seed["act_a"].id,
        activity_version_id=seed["act_ver_a"].id,
        workflow_definition_id=wf.id,
        workflow_trigger_id=trig.id,
        trigger_type="schedule",
        idempotency_key="sched-1",
        status="queued",
        triggered_at_sim_time=datetime.now(UTC),
    )
    repo.create_execution(exe)

    step = WorkflowExecutionStep(
        organization_id=seed["org_a"].id,
        store_id=seed["store_a1"].id,
        workflow_execution_id=exe.id,
        step_key="step_1",
        step_type="capability",
        capability_key="internal.erp.create_purchase_order",
        status="awaiting_approval",
        idempotency_key="step-1-idem",
        step_spec_snapshot_json={"step_key": "step_1", "on_failure": "fail_fast"},
    )
    repo.create_step(step)

    approval = HApprovalRequest(
        organization_id=seed["org_a"].id,
        store_id=seed["store_a1"].id,
        activity_code="AUT-12",
        source_channel="autonomous_worker",
        target_type="capability_invocation",
        target_id=uuid.uuid4(),
        workflow_execution_step_id=step.id,
        idempotency_key=f"ha-{uuid.uuid4().hex}",
        expires_at=datetime.now(UTC) + timedelta(minutes=30),
    )
    db_session.add(approval)
    db_session.flush()

    assert approval.workflow_execution_step_id == step.id
    assert approval.workflow_execution_step is not None
    assert approval.workflow_execution_step.step_spec_snapshot_json["on_failure"] == "fail_fast"

    art = GeneratedArtifact(
        organization_id=seed["org_a"].id,
        store_id=seed["store_a1"].id,
        artifact_type="report",
        source_type="workflow_execution",
        source_id=exe.id,
        title="Workflow Summary",
        artifact_payload_json={"rows": 3},
    )
    repo.create_artifact(art)
    assert repo.get_artifact_by_id(art.id) is not None


def test_force_rls_cross_tenant_and_global_template_protection(
    runtime_db_session: Session,
    test_database_url: str | None,
) -> None:
    if not test_database_url:
        pytest.skip("TEST_DATABASE_URL not set.")

    seed_engine = create_engine(test_database_url, pool_pre_ping=True)
    seed_session_factory = sessionmaker(
        bind=seed_engine, autoflush=False, autocommit=False, expire_on_commit=False
    )
    seed_db = seed_session_factory()
    try:
        seed = _seed_two_orgs(seed_db)
        wf_global = _make_wf_def(
            org_id=None,
            store_id=None,
            key=f"wf_global_{uuid.uuid4().hex[:6]}",
            version=1,
            status="published",
        )
        wf_a = _make_wf_def(
            org_id=seed["org_a"].id,
            store_id=seed["store_a1"].id,
            key="wf_a_only",
            version=1,
            status="published",
        )
        wf_b = _make_wf_def(
            org_id=seed["org_b"].id,
            store_id=seed["store_b1"].id,
            key="wf_b_only",
            version=1,
            status="published",
        )
        seed_db.add_all([wf_global, wf_a, wf_b])
        seed_db.commit()
    finally:
        seed_db.close()
        seed_engine.dispose()

    try:
        # Connect as app_runtime under Org A / Store A1
        security_context.set_security_context(
            runtime_db_session,
            organization_id=seed["org_a"].id,
            store_id=seed["store_a1"].id,
            actor_role="Manager",
            scope_mode="store",
            actor_user_id=seed["user_a"].id,
        )
        repo = WorkflowRepository(runtime_db_session)
        visible_keys = {d.workflow_key for d in repo.list_definitions()}
        assert wf_global.workflow_key in visible_keys
        assert "wf_a_only" in visible_keys
        assert "wf_b_only" not in visible_keys

        # app_runtime cannot DELETE from workflow_definitions
        with pytest.raises(ProgrammingError):
            runtime_db_session.execute(
                text("DELETE FROM public.workflow_definitions WHERE id = :id"),
                {"id": wf_a.id},
            )
        runtime_db_session.rollback()

        # Tenant cannot INSERT global template (organization_id IS NULL)
        security_context.set_security_context(
            runtime_db_session,
            organization_id=seed["org_a"].id,
            store_id=seed["store_a1"].id,
            actor_role="Manager",
            scope_mode="store",
            actor_user_id=seed["user_a"].id,
        )
        with pytest.raises(DBAPIError):
            runtime_db_session.execute(
                text(
                    "INSERT INTO public.workflow_definitions "
                    "(id, organization_id, store_id, workflow_key, version_number, spec_hash) "
                    "VALUES (:id, NULL, NULL, 'evil_global', 1, '0000')"
                ),
                {"id": uuid.uuid4()},
            )
        runtime_db_session.rollback()
    finally:
        runtime_db_session.rollback()
        _truncate_test_database(test_database_url)


def test_analytics_readonly_denied_workflow_tables_and_functions(
    analytics_db_session: Session,
) -> None:
    for table in (
        "workflow_definitions",
        "workflow_triggers",
        "workflow_executions",
        "workflow_execution_steps",
        "generated_artifacts",
    ):
        with pytest.raises(ProgrammingError):
            analytics_db_session.execute(text(f"SELECT 1 FROM public.{table} LIMIT 1"))
        analytics_db_session.rollback()

    with pytest.raises(ProgrammingError):
        analytics_db_session.execute(
            text("SELECT * FROM security_ctx.worker_claim_next_workflow_step('w1', 60, now())")
        )
    analytics_db_session.rollback()


def test_worker_claim_concurrency_and_lease_recovery(
    test_database_url: str | None,
) -> None:
    if not test_database_url:
        pytest.skip("TEST_DATABASE_URL not set.")

    engine = create_engine(test_database_url, pool_pre_ping=True)
    session_factory = sessionmaker(
        bind=engine, autoflush=False, autocommit=False, expire_on_commit=False
    )
    seed_db = session_factory()
    try:
        seed = _seed_two_orgs(seed_db)

        # Create a non-idempotent write capability version for reconciliation test
        cap_def = CapabilityDefinition(
            organization_id=seed["org_a"].id,
            store_id=seed["store_a1"].id,
            capability_key=f"internal.test.non_idem_{uuid.uuid4().hex[:6]}",
            name="Non-Idem Write",
            capability_source="internal",
            department="inventory",
            category="test",
            lifecycle_status="enabled",
            is_enabled=True,
        )
        seed_db.add(cap_def)
        seed_db.flush()

        cap_ver = CapabilityVersion(
            organization_id=seed["org_a"].id,
            store_id=seed["store_a1"].id,
            capability_definition_id=cap_def.id,
            version_number=1,
            version_status="published",
            rw_classification="write",
            side_effect_class="financial_commitment",
            risk_level="high",
            autonomy_eligibility="auto_eligible",
            scope_support="store_required",
            idempotency_mode="non_idempotent",
            verification_mode="none",
            input_schema_json={"type": "object"},
            schema_hash="c" * 64,
            spec_hash="d" * 64,
        )
        seed_db.add(cap_ver)
        seed_db.flush()

        wf = _make_wf_def(
            org_id=seed["org_a"].id,
            store_id=seed["store_a1"].id,
            key=f"wf_worker_{uuid.uuid4().hex[:6]}",
            version=1,
            status="published",
            max_parallel=2,
        )
        seed_db.add(wf)
        seed_db.flush()

        exe = WorkflowExecution(
            organization_id=seed["org_a"].id,
            store_id=seed["store_a1"].id,
            workflow_definition_id=wf.id,
            trigger_type="manual",
            idempotency_key=f"wk-{uuid.uuid4().hex}",
            status="queued",
            triggered_at_sim_time=datetime.now(UTC),
        )
        seed_db.add(exe)
        seed_db.flush()

        step1 = WorkflowExecutionStep(
            organization_id=seed["org_a"].id,
            store_id=seed["store_a1"].id,
            workflow_execution_id=exe.id,
            step_key="s1",
            step_type="condition",
            status="queued",
            max_retries=2,
            idempotency_key=f"s1-{uuid.uuid4().hex}",
            step_spec_snapshot_json={"step_key": "s1", "on_failure": "fail_fast"},
        )
        step2 = WorkflowExecutionStep(
            organization_id=seed["org_a"].id,
            store_id=seed["store_a1"].id,
            workflow_execution_id=exe.id,
            step_key="s2",
            step_type="capability",
            capability_key=cap_def.capability_key,
            capability_version_id=cap_ver.id,
            status="queued",
            max_retries=2,
            idempotency_key=f"s2-{uuid.uuid4().hex}",
            step_spec_snapshot_json={"step_key": "s2", "on_failure": "fail_fast"},
        )
        seed_db.add_all([step1, step2])
        seed_db.commit()
    finally:
        seed_db.close()

    s_w1 = session_factory()
    s_w2 = session_factory()
    try:
        # Test empty worker_id fails closed
        with pytest.raises(DBAPIError):
            security_context.worker_claim_next_workflow_step(s_w1, worker_id="   ")
        s_w1.rollback()

        # Concurrent claims from two separate connections must claim distinct steps
        now = datetime.now(UTC)
        c1 = security_context.worker_claim_next_workflow_step(
            s_w1, worker_id="worker-1", lease_seconds=60, now=now
        )
        assert c1 is not None
        # Commit claim transaction immediately (matching AutonomousWorkerService.run_once)
        # before opening a second claim for the same store, and verify system_worker context.
        security_context.set_security_context(
            s_w1,
            organization_id=c1[2],
            store_id=c1[3],
            actor_role="system_worker",
            scope_mode="store",
            actor_user_id=None,
            job_id=c1[0],
        )
        s_w1.commit()

        c2 = security_context.worker_claim_next_workflow_step(
            s_w2, worker_id="worker-2", lease_seconds=60, now=now
        )
        assert c2 is not None
        assert c1[0] != c2[0]
        s_w2.commit()

        # Invalid/unclaimed job_id for system_worker fails closed
        with pytest.raises(DBAPIError):
            security_context.set_security_context(
                s_w1,
                organization_id=seed["org_a"].id,
                store_id=seed["store_a1"].id,
                actor_role="system_worker",
                scope_mode="store",
                actor_user_id=None,
                job_id=uuid.uuid4(),
            )
        s_w1.rollback()

        # Recover expired leases: step1 requeued, step2 -> reconciliation_required
        future = now + timedelta(seconds=120)
        req, fail, rec = security_context.worker_recover_expired_workflow_leases(
            s_w1, now=future, backoff_base_seconds=10
        )
        s_w1.commit()
        assert req == 1
        assert fail == 0
        assert rec == 1

        # Verify pause fence blocks claiming
        pause_state = (
            s_w1.query(AutonomousExecutionState)
            .filter_by(store_id=seed["store_a1"].id)
            .one()
        )
        pause_state.status = "paused"
        s_w1.commit()

        c3 = security_context.worker_claim_next_workflow_step(
            s_w1, worker_id="worker-3", lease_seconds=60, now=future + timedelta(seconds=60)
        )
        assert c3 is None
        s_w1.commit()
    finally:
        s_w1.close()
        s_w2.close()
        engine.dispose()
        _truncate_test_database(test_database_url)

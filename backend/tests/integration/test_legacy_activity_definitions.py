"""Real PostgreSQL tests for Milestone A.6 (0013_legacy_activity_definitions)."""

import uuid
from typing import Any

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from app.core.security import hash_password
from app.db.security_context import set_security_context
from app.models.activity import ActivityDefinition, ActivityVersion
from app.models.organization import Organization
from app.models.store import Store
from app.models.user import User

_EXPECTED_CODES = {
    "MON-01",
    "MON-05",
    "MON-07",
    "MON-09",
    "MON-10",
    "AUT-11",
    "AUT-12",
    "AUT-13",
    "AUT-22",
    "AUT-30",
}


def _seed_tenants(test_database_url: str) -> dict[str, Any]:
    engine = create_engine(test_database_url, pool_pre_ping=True)
    SessionFactory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with SessionFactory() as db:
        org1 = Organization(code=f"a6-o1-{uuid.uuid4().hex[:6]}", name="A6 Org 1")
        org2 = Organization(code=f"a6-o2-{uuid.uuid4().hex[:6]}", name="A6 Org 2")
        db.add_all([org1, org2])
        db.flush()

        s1a = Store(organization_id=org1.id, code="S1A", name="A6 Store 1A", is_active=True)
        s1b = Store(organization_id=org1.id, code="S1B", name="A6 Store 1B", is_active=True)
        s2a = Store(organization_id=org2.id, code="S2A", name="A6 Store 2A", is_active=True)
        db.add_all([s1a, s1b, s2a])
        db.flush()

        admin1 = User(
            organization_id=org1.id,
            store_id=None,
            email=f"a6-adm1-{uuid.uuid4().hex[:6]}@example.com",
            full_name="A6 Admin 1",
            password_hash=hash_password("StrongPassword!123"),
            role="Administrator",
            is_active=True,
        )
        mgr1a = User(
            organization_id=org1.id,
            store_id=s1a.id,
            email=f"a6-mgr1a-{uuid.uuid4().hex[:6]}@example.com",
            full_name="A6 Mgr 1A",
            password_hash=hash_password("StrongPassword!123"),
            role="Manager",
            is_active=True,
        )
        admin2 = User(
            organization_id=org2.id,
            store_id=None,
            email=f"a6-adm2-{uuid.uuid4().hex[:6]}@example.com",
            full_name="A6 Admin 2",
            password_hash=hash_password("StrongPassword!123"),
            role="Administrator",
            is_active=True,
        )
        db.add_all([admin1, mgr1a, admin2])
        db.commit()
        ids = {
            "org1": org1.id,
            "org2": org2.id,
            "s1a": s1a.id,
            "s1b": s1b.id,
            "s2a": s2a.id,
            "admin1": admin1.id,
            "mgr1a": mgr1a.id,
            "admin2": admin2.id,
        }
    engine.dispose()
    return ids


def _cleanup_tenants(test_database_url: str, ids: dict[str, Any]) -> None:
    engine = create_engine(test_database_url, pool_pre_ping=True)
    with Session(engine) as db:
        db.execute(
            text(
                "UPDATE public.activity_definitions SET active_version_id = NULL "
                "WHERE organization_id IN (:o1, :o2)"
            ),
            {"o1": ids["org1"], "o2": ids["org2"]},
        )
        db.execute(
            text(
                "DELETE FROM public.activity_versions "
                "WHERE organization_id IN (:o1, :o2) AND version_status = 'draft'"
            ),
            {"o1": ids["org1"], "o2": ids["org2"]},
        )
        db.execute(
            text("DELETE FROM public.activity_definitions WHERE organization_id IN (:o1, :o2)"),
            {"o1": ids["org1"], "o2": ids["org2"]},
        )
        db.execute(
            text("DELETE FROM public.users WHERE organization_id IN (:o1, :o2)"),
            {"o1": ids["org1"], "o2": ids["org2"]},
        )
        db.execute(
            text("DELETE FROM public.stores WHERE organization_id IN (:o1, :o2)"),
            {"o1": ids["org1"], "o2": ids["org2"]},
        )
        db.execute(
            text("DELETE FROM public.organizations WHERE id IN (:o1, :o2)"),
            {"o1": ids["org1"], "o2": ids["org2"]},
        )
        db.commit()
    engine.dispose()


def test_seeded_legacy_activities_and_classifications(
    test_database_url: str | None,
    test_runtime_database_url: str | None,
) -> None:
    if not (test_database_url and test_runtime_database_url):
        pytest.skip("TEST_DATABASE_URL and TEST_RUNTIME_DATABASE_URL required")
    ids = _seed_tenants(test_database_url)
    rt_engine = create_engine(test_runtime_database_url, pool_pre_ping=True)
    try:
        with Session(rt_engine) as db:
            # Fail-closed when no context is set
            assert db.scalars(select(ActivityDefinition)).all() == []

            set_security_context(
                db,
                organization_id=ids["org1"],
                store_id=ids["s1a"],
                actor_role="Manager",
                scope_mode="store",
                actor_user_id=ids["mgr1a"],
            )
            defs = db.scalars(
                select(ActivityDefinition).where(
                    ActivityDefinition.creation_source == "system_seed"
                )
            ).all()
            by_code = {d.activity_code: d for d in defs}
            assert set(by_code.keys()) == _EXPECTED_CODES

            for code, d in by_code.items():
                assert d.organization_id is None
                assert d.store_id is None
                assert d.status == "published"
                assert d.legacy_code == code
                assert d.active_version_id is not None

            vers = {
                v.activity_definition_id: v
                for v in db.scalars(
                    select(ActivityVersion).where(
                        ActivityVersion.activity_definition_id.in_([d.id for d in defs])
                    )
                ).all()
            }
            for code in ("MON-01", "MON-05", "MON-07", "MON-09", "MON-10"):
                v = vers[by_code[code].id]
                assert v.version_status == "published"
                assert v.autonomy_tier == "read_only"
                assert v.spec_json["classification"] == "M"

            for code in ("AUT-11", "AUT-22", "AUT-30"):
                v = vers[by_code[code].id]
                assert v.autonomy_tier == "auto_execute"
                assert v.spec_json["classification"] == "A"
                assert v.spec_json["requires_h_approval"] is False

            for code in ("AUT-12", "AUT-13"):
                v = vers[by_code[code].id]
                assert v.autonomy_tier == "h_approval_required"
                assert v.spec_json["classification"] == "H"
                assert v.spec_json["requires_h_approval"] is True

            # Verify AUT-13 before AUT-12 precedence metadata
            v13 = vers[by_code["AUT-13"].id]
            v12 = vers[by_code["AUT-12"].id]
            assert v13.spec_json["precedence_rank"] < v12.spec_json["precedence_rank"]
            assert "AUT-12" in v13.spec_json["supersedes"]
            assert "AUT-13" in v12.spec_json["deferred_when_active"]
    finally:
        rt_engine.dispose()
        _cleanup_tenants(test_database_url, ids)


def test_global_templates_immutable_and_rls_isolated(
    test_database_url: str | None,
    test_runtime_database_url: str | None,
) -> None:
    if not (test_database_url and test_runtime_database_url):
        pytest.skip("TEST_DATABASE_URL and TEST_RUNTIME_DATABASE_URL required")
    ids = _seed_tenants(test_database_url)
    rt_engine = create_engine(test_runtime_database_url, pool_pre_ping=True)
    try:
        # 1. Administrator and Manager cannot update or delete global templates
        for role, store_id, scope_mode, user_id in (
            ("Administrator", None, "org_wide", ids["admin1"]),
            ("Manager", ids["s1a"], "store", ids["mgr1a"]),
        ):
            with Session(rt_engine) as db:
                set_security_context(
                    db,
                    organization_id=ids["org1"],
                    store_id=store_id,
                    actor_role=role,
                    scope_mode=scope_mode,
                    actor_user_id=user_id,
                )
                updated = db.execute(
                    text(
                        "UPDATE public.activity_definitions SET status = 'disabled' "
                        "WHERE organization_id IS NULL"
                    )
                )
                assert updated.rowcount == 0
                deleted = db.execute(
                    text("DELETE FROM public.activity_definitions WHERE organization_id IS NULL")
                )
                assert deleted.rowcount == 0

                # Cannot insert a global template (organization_id IS NULL)
                with pytest.raises(DBAPIError):
                    db.execute(
                        text(
                            "INSERT INTO public.activity_definitions ("
                            "id, organization_id, store_id, activity_code, name, department, "
                            "activity_kind, creation_source, status) VALUES ("
                            "gen_random_uuid(), NULL, NULL, 'ROGUE-1', 'Rogue', 'custom', "
                            "'monitoring', 'api', 'draft')"
                        )
                    )
                db.rollback()

        # 2. Tenant-scoped activity isolation under FORCE RLS + version immutability
        custom_id = uuid.uuid4()
        custom_ver_id = uuid.uuid4()
        with Session(rt_engine) as db:
            set_security_context(
                db,
                organization_id=ids["org1"],
                store_id=ids["s1a"],
                actor_role="Manager",
                scope_mode="store",
                actor_user_id=ids["mgr1a"],
            )
            db.execute(
                text(
                    "INSERT INTO public.activity_definitions ("
                    "id, organization_id, store_id, activity_code, name, department, "
                    "activity_kind, creation_source, status) VALUES ("
                    ":id, :org_id, :store_id, 'CUSTOM-1A', 'Custom 1A', 'custom', "
                    "'monitoring', 'api', 'draft')"
                ),
                {"id": custom_id, "org_id": ids["org1"], "store_id": ids["s1a"]},
            )
            db.execute(
                text(
                    "INSERT INTO public.activity_versions ("
                    "id, organization_id, store_id, activity_definition_id, "
                    "version_number, version_status, schema_version, autonomy_tier, "
                    "spec_json, spec_hash) VALUES ("
                    ":vid, :org_id, :store_id, :did, 1, 'draft', 1, 'read_only', "
                    "'{}'::jsonb, 'abc')"
                ),
                {
                    "vid": custom_ver_id,
                    "org_id": ids["org1"],
                    "store_id": ids["s1a"],
                    "did": custom_id,
                },
            )
            # Manager cannot DELETE activity_versions (REVOKE DELETE)
            with pytest.raises(DBAPIError):
                db.execute(
                    text("DELETE FROM public.activity_versions WHERE id = :vid"),
                    {"vid": custom_ver_id},
                )
            db.rollback()

        # Re-insert custom_id cleanly and verify Org 2 cannot see it
        with Session(rt_engine) as db:
            set_security_context(
                db,
                organization_id=ids["org1"],
                store_id=ids["s1a"],
                actor_role="Manager",
                scope_mode="store",
                actor_user_id=ids["mgr1a"],
            )
            db.execute(
                text(
                    "INSERT INTO public.activity_definitions ("
                    "id, organization_id, store_id, activity_code, name, department, "
                    "activity_kind, creation_source, status) VALUES ("
                    ":id, :org_id, :store_id, 'CUSTOM-1A', 'Custom 1A', 'custom', "
                    "'monitoring', 'api', 'draft')"
                ),
                {"id": custom_id, "org_id": ids["org1"], "store_id": ids["s1a"]},
            )
            db.commit()

        with Session(rt_engine) as db2:
            set_security_context(
                db2,
                organization_id=ids["org2"],
                store_id=None,
                actor_role="Administrator",
                scope_mode="org_wide",
                actor_user_id=ids["admin2"],
            )
            seen = db2.scalars(
                select(ActivityDefinition).where(ActivityDefinition.id == custom_id)
            ).all()
            assert seen == []
    finally:
        rt_engine.dispose()
        _cleanup_tenants(test_database_url, ids)


def test_published_version_trigger_blocks_mutation(
    test_database_url: str | None,
) -> None:
    if not test_database_url:
        pytest.skip("TEST_DATABASE_URL required")
    engine = create_engine(test_database_url, pool_pre_ping=True)
    try:
        with Session(engine) as db:
            with pytest.raises(DBAPIError, match="immutable"):
                db.execute(
                    text(
                        "UPDATE public.activity_versions SET spec_hash = 'tampered' "
                        "WHERE version_status = 'published'"
                    )
                )
            db.rollback()
    finally:
        engine.dispose()

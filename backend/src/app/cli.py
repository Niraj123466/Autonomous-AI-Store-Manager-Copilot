"""CLI entrypoints for operational tasks (bootstrap-admin, seed-demo)."""

import argparse
import sys

from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.db.session import SessionLocal, create_db_engine
from app.repositories.conversation_repository import ConversationRepository
from app.repositories.mcp_server_repository import MCPServerRepository
from app.services import audit_service
from app.services.mcp_config_sync_service import MCPConfigSyncService
from app.services.mcp_credentials import CredentialVault
from app.services.seed_service import SeedEnvironmentError, seed_demo_data
from app.services.user_service import BootstrapConfigError, bootstrap_initial_admin


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Autonomous Store Manager CLI")
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser(
        "bootstrap-admin",
        help="Idempotently create configured organization and initial Administrator.",
    )
    subparsers.add_parser(
        "seed-demo",
        help="Idempotently seed demo store data (development/demo/test only).",
    )
    subparsers.add_parser(
        "sync-mcp-config",
        help="Idempotently synchronize MCP servers from MCP_SERVERS_CONFIG_PATH.",
    )
    subparsers.add_parser(
        "rotate-mcp-credentials",
        help="Re-encrypt stored MCP server credentials to the active encryption key.",
    )
    subparsers.add_parser(
        "purge-expired-conversations",
        help="Purge expired conversations with no active proposals (audit logs untouched).",
    )
    worker_parser = subparsers.add_parser(
        "run-execution-worker",
        help="Run the PostgreSQL-backed Autonomous Execution worker loop (ADR-031).",
    )
    worker_parser.add_argument(
        "--max-iterations",
        type=int,
        default=None,
        help="Optional iteration cap (useful for smoke runs).",
    )
    worker_parser.add_argument(
        "--poll-interval",
        type=float,
        default=2.0,
        help="Seconds to sleep when no queued jobs are available.",
    )
    args = parser.parse_args(argv)

    # Least-privilege CLI session routing:
    # - Platform/bootstrap (bootstrap-admin, seed-demo) & cross-tenant maintenance
    #   (rotate-mcp-credentials, purge-expired-conversations) use migration_database_url.
    # - Tenant-scoped config sync (sync-mcp-config) & worker (run-execution-worker)
    #   use app_runtime (SessionLocal) with explicit security_ctx.
    if args.command in {
        "bootstrap-admin",
        "seed-demo",
        "rotate-mcp-credentials",
        "purge-expired-conversations",
    }:
        maint_engine = create_db_engine(get_settings().migration_database_url)
        maint_factory = sessionmaker(
            bind=maint_engine, autoflush=False, autocommit=False, expire_on_commit=False
        )
        db: Session = maint_factory()
    else:
        maint_engine = None
        db = SessionLocal()
    try:
        if args.command == "bootstrap-admin":
            admin = bootstrap_initial_admin(db)
            if admin is None:
                print("Bootstrap skipped: Administrator already exists.")
            else:
                print(f"Bootstrap complete: created initial Administrator {admin.email}.")
            return 0

        if args.command == "seed-demo":
            store = seed_demo_data(db)
            print(f"Demo seed complete: store {store.code} ready.")
            return 0

        if args.command == "sync-mcp-config":
            result = MCPConfigSyncService().sync_from_file(db)
            db.commit()
            print(
                f"MCP config sync complete: created={result.created}, "
                f"updated={result.updated}, failed={result.failed}."
            )
            return 0 if result.failed == 0 else 1

        if args.command == "rotate-mcp-credentials":
            vault = CredentialVault(get_settings())
            repo = MCPServerRepository()
            rotated = 0
            for server in repo.list_all_non_deleted(db):
                new_auth, changed = vault.rotate_auth_config(server.auth_config_json)
                if changed:
                    server.auth_config_json = new_auth
                    rotated += 1
                    audit_service.record_event(
                        db,
                        event_type="mcp.credentials.rotated",
                        outcome="success",
                        visibility_scope="admin_only",
                        organization_id=server.organization_id,
                        store_id=server.store_id,
                        actor_role="System",
                        target_type="mcp_server",
                        target_id=str(server.id),
                        details={"key_version": vault.active_key_version},
                    )
            db.commit()
            print(f"MCP credential rotation complete: rotated={rotated} servers.")
            return 0

        if args.command == "purge-expired-conversations":
            purged = ConversationRepository().purge_expired(db)
            db.commit()
            print(f"Conversation retention purge complete: purged={purged}.")
            return 0

        if args.command == "run-execution-worker":
            from app.db.session import engine as runtime_engine
            from app.observability import (
                configure_logging,
                init_langfuse,
                init_telemetry,
                instrument_httpx,
                instrument_sqlalchemy_engine,
            )
            from app.services.autonomous_worker_service import AutonomousWorkerService

            settings = get_settings()
            configure_logging(
                service_name=f"{settings.otel_service_name}-worker",
                environment=settings.app_env,
                level=settings.log_level,
                log_format=settings.log_format,
            )
            init_telemetry(settings, service_name_override=f"{settings.otel_service_name}-worker")
            instrument_sqlalchemy_engine(runtime_engine, db_role="worker")
            instrument_httpx()
            init_langfuse(settings)

            db.close()
            AutonomousWorkerService().run_loop(
                poll_interval_seconds=args.poll_interval,
                max_iterations=args.max_iterations,
            )
            return 0
    except (BootstrapConfigError, SeedEnvironmentError) as exc:
        print(f"Command failed: {exc}", file=sys.stderr)
        return 1
    finally:
        db.close()
        if maint_engine is not None:
            maint_engine.dispose()

    return 1


if __name__ == "__main__":
    raise SystemExit(main())

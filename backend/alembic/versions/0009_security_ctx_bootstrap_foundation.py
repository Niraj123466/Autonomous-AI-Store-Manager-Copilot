"""Create security_ctx schema, active_contexts, bootstrap, and context functions.

Revision ID: 0009_security_ctx_bootstrap
Revises: 0008_runtime_grants
Create Date: 2026-12-20 11:10:00.000000

Note: Does NOT enable RLS or FORCE ROW LEVEL SECURITY (Milestone A.4).
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0009_security_ctx_bootstrap"
down_revision: str | Sequence[str] | None = "0008_runtime_grants"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("CREATE SCHEMA IF NOT EXISTS security_ctx;")
    op.execute("REVOKE ALL ON SCHEMA security_ctx FROM PUBLIC;")

    op.execute(
        """
        CREATE TABLE security_ctx.active_contexts (
            backend_pid INTEGER NOT NULL,
            txid XID8 NOT NULL,
            organization_id UUID NOT NULL,
            store_id UUID NULL,
            actor_role TEXT NOT NULL,
            scope_mode TEXT NOT NULL,
            actor_user_id UUID NULL,
            job_id UUID NULL,
            established_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (backend_pid, txid)
        );
        """
    )
    op.execute("REVOKE ALL ON TABLE security_ctx.active_contexts FROM PUBLIC;")

    # 1. Constrained authentication bootstrap functions (no password_hash or raw secrets returned)
    op.execute(
        """
        CREATE OR REPLACE FUNCTION security_ctx.authenticate_login(p_email text)
        RETURNS TABLE (
            user_id uuid,
            organization_id uuid,
            store_id uuid,
            role text,
            is_active boolean
        )
        LANGUAGE plpgsql
        STABLE
        SECURITY DEFINER
        SET search_path = pg_catalog, security_ctx
        AS $$
        BEGIN
            IF p_email IS NULL OR length(trim(p_email)) = 0 THEN
                RETURN;
            END IF;
            RETURN QUERY
            SELECT u.id, u.organization_id, u.store_id, u.role::text, u.is_active
            FROM public.users u
            WHERE lower(u.email) = lower(trim(p_email))
            LIMIT 1;
        END;
        $$;
        """
    )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION security_ctx.authenticate_session(
            p_session_id uuid,
            p_user_id uuid
        )
        RETURNS TABLE (
            user_id uuid,
            organization_id uuid,
            store_id uuid,
            role text,
            session_expires_at timestamptz
        )
        LANGUAGE plpgsql
        STABLE
        SECURITY DEFINER
        SET search_path = pg_catalog, security_ctx
        AS $$
        BEGIN
            IF p_session_id IS NULL OR p_user_id IS NULL THEN
                RETURN;
            END IF;
            RETURN QUERY
            SELECT u.id, u.organization_id, u.store_id, u.role::text, s.expires_at
            FROM public.user_sessions s
            JOIN public.users u ON u.id = s.user_id
            WHERE s.id = p_session_id
              AND s.user_id = p_user_id
              AND s.revoked_at IS NULL
              AND s.expires_at > now()
              AND u.is_active = true
            LIMIT 1;
        END;
        $$;
        """
    )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION security_ctx.authenticate_refresh_token(p_token_hash text)
        RETURNS TABLE (
            token_id uuid,
            session_id uuid,
            user_id uuid,
            organization_id uuid,
            store_id uuid,
            role text,
            is_active boolean,
            token_expires_at timestamptz,
            token_used_at timestamptz,
            token_revoked_at timestamptz,
            session_expires_at timestamptz,
            session_revoked_at timestamptz
        )
        LANGUAGE plpgsql
        STABLE
        SECURITY DEFINER
        SET search_path = pg_catalog, security_ctx
        AS $$
        BEGIN
            IF p_token_hash IS NULL OR length(trim(p_token_hash)) = 0 THEN
                RETURN;
            END IF;
            RETURN QUERY
            SELECT
                rt.id,
                s.id,
                u.id,
                u.organization_id,
                u.store_id,
                u.role::text,
                u.is_active,
                rt.expires_at,
                rt.used_at,
                rt.revoked_at,
                s.expires_at,
                s.revoked_at
            FROM public.refresh_tokens rt
            JOIN public.user_sessions s ON s.id = rt.session_id
            JOIN public.users u ON u.id = s.user_id
            WHERE rt.token_hash = p_token_hash
            LIMIT 1;
        END;
        $$;
        """
    )

    # 2. Validated, transaction-immutable context setter
    op.execute(
        """
        CREATE OR REPLACE FUNCTION security_ctx.set_context(
            p_organization_id uuid,
            p_store_id uuid,
            p_actor_role text,
            p_scope_mode text,
            p_actor_user_id uuid DEFAULT NULL,
            p_job_id uuid DEFAULT NULL
        )
        RETURNS void
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, security_ctx
        AS $$
        DECLARE
            v_pid integer := pg_backend_pid();
            v_txid xid8 := pg_current_xact_id();
            v_existing security_ctx.active_contexts%ROWTYPE;
            v_job_valid boolean := false;
        BEGIN
            IF p_organization_id IS NULL THEN
                RAISE EXCEPTION 'security_ctx: organization_id is required';
            END IF;
            IF p_scope_mode NOT IN ('store', 'org_wide') THEN
                RAISE EXCEPTION 'security_ctx: invalid scope_mode';
            END IF;
            IF p_actor_role NOT IN ('Administrator', 'Manager', 'system_worker') THEN
                RAISE EXCEPTION 'security_ctx: invalid actor_role';
            END IF;

            IF NOT EXISTS (
                SELECT 1 FROM public.organizations o WHERE o.id = p_organization_id
            ) THEN
                RAISE EXCEPTION 'security_ctx: unknown organization_id';
            END IF;

            IF p_store_id IS NOT NULL AND NOT EXISTS (
                SELECT 1 FROM public.stores s
                WHERE s.id = p_store_id
                  AND s.organization_id = p_organization_id
                  AND s.is_active = true
            ) THEN
                RAISE EXCEPTION
                    'security_ctx: store_id does not belong to organization_id or is inactive';
            END IF;

            IF p_actor_role = 'Manager' THEN
                IF p_scope_mode <> 'store' OR p_store_id IS NULL OR p_actor_user_id IS NULL THEN
                    RAISE EXCEPTION
                        'security_ctx: Manager requires store scope, store_id, and actor_user_id';
                END IF;
                IF NOT EXISTS (
                    SELECT 1 FROM public.users u
                    WHERE u.id = p_actor_user_id
                      AND u.organization_id = p_organization_id
                      AND u.store_id = p_store_id
                      AND u.role = 'Manager'
                      AND u.is_active = true
                ) THEN
                    RAISE EXCEPTION 'security_ctx: unauthorized Manager context';
                END IF;
            ELSIF p_actor_role = 'Administrator' THEN
                IF p_actor_user_id IS NULL THEN
                    RAISE EXCEPTION 'security_ctx: Administrator requires actor_user_id';
                END IF;
                IF p_scope_mode = 'org_wide' AND p_store_id IS NOT NULL THEN
                    RAISE EXCEPTION 'security_ctx: org_wide scope requires NULL store_id';
                END IF;
                IF p_scope_mode = 'store' AND p_store_id IS NULL THEN
                    RAISE EXCEPTION 'security_ctx: store scope requires non-NULL store_id';
                END IF;
                IF NOT EXISTS (
                    SELECT 1 FROM public.users u
                    WHERE u.id = p_actor_user_id
                      AND u.organization_id = p_organization_id
                      AND u.role = 'Administrator'
                      AND u.is_active = true
                ) THEN
                    RAISE EXCEPTION 'security_ctx: unauthorized Administrator context';
                END IF;
            ELSIF p_actor_role = 'system_worker' THEN
                IF p_scope_mode <> 'store'
                   OR p_store_id IS NULL
                   OR p_job_id IS NULL
                   OR p_actor_user_id IS NOT NULL THEN
                    RAISE EXCEPTION
                        'security_ctx: system_worker requires store, job_id, NULL user';
                END IF;
                SELECT EXISTS (
                    SELECT 1 FROM public.autonomous_execution_jobs j
                    WHERE j.id = p_job_id
                      AND j.organization_id = p_organization_id
                      AND j.store_id = p_store_id
                      AND j.status IN ('evaluating', 'executing', 'verifying')
                ) INTO v_job_valid;
                IF NOT v_job_valid THEN
                    RAISE EXCEPTION 'security_ctx: unauthorized system_worker job context';
                END IF;
            END IF;

            SELECT * INTO v_existing
            FROM security_ctx.active_contexts ac
            WHERE ac.backend_pid = v_pid AND ac.txid = v_txid;

            IF FOUND THEN
                IF v_existing.organization_id = p_organization_id
                   AND v_existing.store_id IS NOT DISTINCT FROM p_store_id
                   AND v_existing.actor_role = p_actor_role
                   AND v_existing.scope_mode = p_scope_mode
                   AND v_existing.actor_user_id IS NOT DISTINCT FROM p_actor_user_id
                   AND v_existing.job_id IS NOT DISTINCT FROM p_job_id THEN
                    RETURN;
                END IF;
                RAISE EXCEPTION 'security_ctx context is immutable within a transaction';
            END IF;

            INSERT INTO security_ctx.active_contexts (
                backend_pid, txid, organization_id, store_id,
                actor_role, scope_mode, actor_user_id, job_id
            ) VALUES (
                v_pid, v_txid, p_organization_id, p_store_id,
                p_actor_role, p_scope_mode, p_actor_user_id, p_job_id
            );
        END;
        $$;
        """
    )

    # 3. Context readers & bounded cleanup
    op.execute(
        """
        CREATE OR REPLACE FUNCTION security_ctx.current_org_id()
        RETURNS uuid
        LANGUAGE sql
        STABLE
        SECURITY DEFINER
        SET search_path = pg_catalog, security_ctx
        AS $$
            SELECT ac.organization_id
            FROM security_ctx.active_contexts ac
            WHERE ac.backend_pid = pg_backend_pid()
              AND ac.txid = pg_current_xact_id()
            LIMIT 1;
        $$;

        CREATE OR REPLACE FUNCTION security_ctx.current_store_id()
        RETURNS uuid
        LANGUAGE sql
        STABLE
        SECURITY DEFINER
        SET search_path = pg_catalog, security_ctx
        AS $$
            SELECT ac.store_id
            FROM security_ctx.active_contexts ac
            WHERE ac.backend_pid = pg_backend_pid()
              AND ac.txid = pg_current_xact_id()
            LIMIT 1;
        $$;

        CREATE OR REPLACE FUNCTION security_ctx.current_role()
        RETURNS text
        LANGUAGE sql
        STABLE
        SECURITY DEFINER
        SET search_path = pg_catalog, security_ctx
        AS $$
            SELECT ac.actor_role
            FROM security_ctx.active_contexts ac
            WHERE ac.backend_pid = pg_backend_pid()
              AND ac.txid = pg_current_xact_id()
            LIMIT 1;
        $$;

        CREATE OR REPLACE FUNCTION security_ctx.current_scope_mode()
        RETURNS text
        LANGUAGE sql
        STABLE
        SECURITY DEFINER
        SET search_path = pg_catalog, security_ctx
        AS $$
            SELECT ac.scope_mode
            FROM security_ctx.active_contexts ac
            WHERE ac.backend_pid = pg_backend_pid()
              AND ac.txid = pg_current_xact_id()
            LIMIT 1;
        $$;

        CREATE OR REPLACE FUNCTION security_ctx.cleanup_stale_contexts(
            p_batch_limit integer DEFAULT 1000
        )
        RETURNS integer
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, security_ctx
        AS $$
        DECLARE
            v_deleted integer := 0;
            v_limit integer := GREATEST(1, LEAST(COALESCE(p_batch_limit, 1000), 10000));
        BEGIN
            DELETE FROM security_ctx.active_contexts
            WHERE ctid IN (
                SELECT ac.ctid
                FROM security_ctx.active_contexts ac
                WHERE ac.txid < pg_snapshot_xmin(pg_current_snapshot())
                LIMIT v_limit
            );
            GET DIAGNOSTICS v_deleted = ROW_COUNT;
            RETURN v_deleted;
        END;
        $$;
        """
    )

    # 4. Strict function privilege grants & revokes
    op.execute(
        """
        REVOKE ALL ON FUNCTION security_ctx.authenticate_login(text) FROM PUBLIC;
        REVOKE ALL ON FUNCTION security_ctx.authenticate_session(uuid, uuid) FROM PUBLIC;
        REVOKE ALL ON FUNCTION security_ctx.authenticate_refresh_token(text) FROM PUBLIC;
        REVOKE ALL ON FUNCTION
            security_ctx.set_context(uuid, uuid, text, text, uuid, uuid) FROM PUBLIC;
        REVOKE ALL ON FUNCTION security_ctx.current_org_id() FROM PUBLIC;
        REVOKE ALL ON FUNCTION security_ctx.current_store_id() FROM PUBLIC;
        REVOKE ALL ON FUNCTION security_ctx.current_role() FROM PUBLIC;
        REVOKE ALL ON FUNCTION security_ctx.current_scope_mode() FROM PUBLIC;
        REVOKE ALL ON FUNCTION security_ctx.cleanup_stale_contexts(integer) FROM PUBLIC;

        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_runtime') THEN
                GRANT USAGE ON SCHEMA security_ctx TO app_runtime;
                GRANT EXECUTE ON FUNCTION
                    security_ctx.authenticate_login(text) TO app_runtime;
                GRANT EXECUTE ON FUNCTION
                    security_ctx.authenticate_session(uuid, uuid) TO app_runtime;
                GRANT EXECUTE ON FUNCTION
                    security_ctx.authenticate_refresh_token(text) TO app_runtime;
                GRANT EXECUTE ON FUNCTION
                    security_ctx.set_context(uuid, uuid, text, text, uuid, uuid) TO app_runtime;
                GRANT EXECUTE ON FUNCTION security_ctx.current_org_id() TO app_runtime;
                GRANT EXECUTE ON FUNCTION security_ctx.current_store_id() TO app_runtime;
                GRANT EXECUTE ON FUNCTION security_ctx.current_role() TO app_runtime;
                GRANT EXECUTE ON FUNCTION security_ctx.current_scope_mode() TO app_runtime;
                GRANT EXECUTE ON FUNCTION
                    security_ctx.cleanup_stale_contexts(integer) TO app_runtime;
            END IF;
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'analytics_readonly') THEN
                REVOKE ALL ON SCHEMA security_ctx FROM analytics_readonly;
                REVOKE ALL ON ALL FUNCTIONS IN SCHEMA security_ctx FROM analytics_readonly;
            END IF;
        END
        $$;
        """
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS security_ctx.cleanup_stale_contexts(integer);")
    op.execute("DROP FUNCTION IF EXISTS security_ctx.current_scope_mode();")
    op.execute("DROP FUNCTION IF EXISTS security_ctx.current_role();")
    op.execute("DROP FUNCTION IF EXISTS security_ctx.current_store_id();")
    op.execute("DROP FUNCTION IF EXISTS security_ctx.current_org_id();")
    op.execute(
        "DROP FUNCTION IF EXISTS security_ctx.set_context(uuid, uuid, text, text, uuid, uuid);"
    )
    op.execute("DROP FUNCTION IF EXISTS security_ctx.authenticate_refresh_token(text);")
    op.execute("DROP FUNCTION IF EXISTS security_ctx.authenticate_session(uuid, uuid);")
    op.execute("DROP FUNCTION IF EXISTS security_ctx.authenticate_login(text);")
    op.execute("DROP TABLE IF EXISTS security_ctx.active_contexts;")
    op.execute("DROP SCHEMA IF EXISTS security_ctx;")

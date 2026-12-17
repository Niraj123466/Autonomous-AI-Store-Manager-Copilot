"""Add security_ctx helpers for scheduler, worker claim/recovery, sync, and pre-auth audit.

Revision ID: 0010_security_ctx_remediation
Revises: 0009_security_ctx_bootstrap_foundation
Create Date: 2026-12-20 11:25:00.000000

Note: Does NOT enable RLS or FORCE ROW LEVEL SECURITY (Milestone A.4).
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0010_security_ctx_remediation"
down_revision: str | Sequence[str] | None = "0009_security_ctx_bootstrap"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. Extend security_ctx.set_context to support system_scheduler and system_sync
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
            IF p_actor_role NOT IN (
                'Administrator', 'Manager', 'system_worker', 'system_scheduler', 'system_sync'
            ) THEN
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
            ELSIF p_actor_role = 'system_scheduler' THEN
                IF p_scope_mode <> 'store'
                   OR p_store_id IS NULL
                   OR p_actor_user_id IS NOT NULL
                   OR p_job_id IS NOT NULL THEN
                    RAISE EXCEPTION
                        'security_ctx: system_scheduler requires store, store_id, NULL user/job';
                END IF;
            ELSIF p_actor_role = 'system_sync' THEN
                IF p_actor_user_id IS NOT NULL OR p_job_id IS NOT NULL THEN
                    RAISE EXCEPTION
                        'security_ctx: system_sync requires NULL actor_user_id and NULL job_id';
                END IF;
                IF p_scope_mode = 'org_wide' AND p_store_id IS NOT NULL THEN
                    RAISE EXCEPTION 'security_ctx: org_wide sync requires NULL store_id';
                END IF;
                IF p_scope_mode = 'store' AND p_store_id IS NULL THEN
                    RAISE EXCEPTION 'security_ctx: store sync requires non-NULL store_id';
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

    # 2. Constrained cross-store worker claim & lease recovery
    op.execute(
        """
        CREATE OR REPLACE FUNCTION security_ctx.worker_claim_next_job(
            p_worker_id text,
            p_lease_seconds integer,
            p_now timestamptz DEFAULT now()
        )
        RETURNS TABLE (
            job_id uuid,
            organization_id uuid,
            store_id uuid
        )
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, security_ctx
        AS $$
        DECLARE
            v_job public.autonomous_execution_jobs%ROWTYPE;
            v_state_status text;
            v_ts timestamptz := COALESCE(p_now, now());
            v_lease integer := GREATEST(10, LEAST(COALESCE(p_lease_seconds, 120), 3600));
        BEGIN
            IF p_worker_id IS NULL OR length(trim(p_worker_id)) = 0 THEN
                RAISE EXCEPTION 'security_ctx: worker_id is required';
            END IF;

            SELECT j.* INTO v_job
            FROM public.autonomous_execution_jobs j
            WHERE j.status = 'queued'
              AND (j.next_retry_at IS NULL OR j.next_retry_at <= v_ts)
              AND NOT EXISTS (
                  SELECT 1 FROM public.autonomous_execution_states st
                  WHERE st.store_id = j.store_id AND st.status = 'paused'
              )
            ORDER BY j.created_at ASC, j.id ASC
            LIMIT 1
            FOR UPDATE SKIP LOCKED;

            IF NOT FOUND THEN
                RETURN;
            END IF;

            INSERT INTO public.autonomous_execution_states (
                id, organization_id, store_id, status, updated_at
            ) VALUES (
                gen_random_uuid(), v_job.organization_id, v_job.store_id, 'active', v_ts
            )
            ON CONFLICT ON CONSTRAINT uq_auto_exec_states_store_id DO NOTHING;

            SELECT st.status INTO v_state_status
            FROM public.autonomous_execution_states st
            WHERE st.store_id = v_job.store_id
            FOR UPDATE;

            IF v_state_status = 'paused' THEN
                RETURN;
            END IF;

            UPDATE public.autonomous_execution_jobs j
            SET status = 'evaluating',
                lifecycle_stage = 'eligibility',
                lease_owner = p_worker_id,
                lease_expires_at = v_ts + make_interval(secs => v_lease),
                started_at = COALESCE(j.started_at, v_ts),
                updated_at = v_ts
            WHERE j.id = v_job.id;

            RETURN QUERY SELECT v_job.id, v_job.organization_id, v_job.store_id;
        END;
        $$;
        """
    )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION security_ctx.worker_recover_expired_leases(
            p_now timestamptz DEFAULT now(),
            p_backoff_base_seconds integer DEFAULT 15,
            p_limit integer DEFAULT 50
        )
        RETURNS TABLE (
            evaluating_requeued integer,
            evaluating_failed integer,
            executing_reconciliation integer,
            verifying_requeued integer
        )
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, security_ctx
        AS $$
        DECLARE
            v_ts timestamptz := COALESCE(p_now, now());
            v_base integer := GREATEST(1, LEAST(COALESCE(p_backoff_base_seconds, 15), 600));
            v_lim integer := GREATEST(1, LEAST(COALESCE(p_limit, 50), 200));
            v_job public.autonomous_execution_jobs%ROWTYPE;
            v_eval_req integer := 0;
            v_eval_fail integer := 0;
            v_exec_rec integer := 0;
            v_ver_req integer := 0;
            v_backoff integer;
        BEGIN
            FOR v_job IN
                SELECT j.*
                FROM public.autonomous_execution_jobs j
                WHERE j.status IN ('evaluating', 'executing', 'verifying')
                  AND j.lease_expires_at IS NOT NULL
                  AND j.lease_expires_at <= v_ts
                ORDER BY j.lease_expires_at ASC
                LIMIT v_lim
                FOR UPDATE SKIP LOCKED
            LOOP
                IF v_job.status = 'evaluating' THEN
                    IF v_job.attempt_count < v_job.max_retries THEN
                        v_backoff := v_base * power(2, v_job.attempt_count)::integer;
                        UPDATE public.autonomous_execution_jobs
                        SET lease_owner = NULL,
                            lease_expires_at = NULL,
                            updated_at = v_ts,
                            attempt_count = v_job.attempt_count + 1,
                            status = 'queued',
                            next_retry_at = v_ts + make_interval(secs => v_backoff),
                            error_code = 'LEASE_EXPIRED_RETRY',
                            error_summary = 'Worker lease expired during evaluation; requeued.'
                        WHERE id = v_job.id;
                        v_eval_req := v_eval_req + 1;
                    ELSE
                        UPDATE public.autonomous_execution_jobs
                        SET lease_owner = NULL,
                            lease_expires_at = NULL,
                            updated_at = v_ts,
                            status = 'failed',
                            error_code = 'MAX_RETRIES_EXCEEDED',
                            error_summary = 'Worker lease expired and max retries exceeded.'
                        WHERE id = v_job.id;
                        v_eval_fail := v_eval_fail + 1;
                    END IF;
                ELSIF v_job.status = 'executing' THEN
                    UPDATE public.autonomous_execution_jobs
                    SET lease_owner = NULL,
                        lease_expires_at = NULL,
                        updated_at = v_ts,
                        status = 'reconciliation_required',
                        error_code = 'EXECUTING_LEASE_EXPIRED',
                        error_summary = (
                            'Lease expired during execution; manual reconciliation required.'
                        )
                    WHERE id = v_job.id;
                    v_exec_rec := v_exec_rec + 1;
                ELSIF v_job.status = 'verifying' THEN
                    UPDATE public.autonomous_execution_jobs
                    SET lease_owner = NULL,
                        lease_expires_at = NULL,
                        updated_at = v_ts,
                        status = 'queued',
                        next_retry_at = v_ts,
                        error_code = 'VERIFYING_LEASE_EXPIRED',
                        error_summary = 'Worker lease expired during verification; requeued.'
                    WHERE id = v_job.id;
                    v_ver_req := v_ver_req + 1;
                END IF;
            END LOOP;

            RETURN QUERY SELECT v_eval_req, v_eval_fail, v_exec_rec, v_ver_req;
        END;
        $$;
        """
    )

    # 3. Constrained pre-authentication security telemetry helper
    op.execute(
        """
        CREATE OR REPLACE FUNCTION security_ctx.record_preauth_security_event(
            p_event_type text,
            p_outcome text,
            p_target_id text,
            p_reason text
        )
        RETURNS void
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, security_ctx
        AS $$
        BEGIN
            IF p_event_type NOT IN (
                'auth.login_failed', 'auth.refresh_failed', 'auth.scheduled_token_denied'
            ) THEN
                RAISE EXCEPTION 'security_ctx: unsupported pre-auth event_type';
            END IF;
            IF p_outcome NOT IN ('failure', 'denied') THEN
                RAISE EXCEPTION 'security_ctx: invalid pre-auth outcome';
            END IF;
            INSERT INTO public.audit_logs (
                id, occurred_at, organization_id, store_id, actor_user_id, actor_role,
                event_type, target_type, target_id, outcome, visibility_scope, details_json
            ) VALUES (
                gen_random_uuid(),
                now(),
                NULL,
                NULL,
                NULL,
                NULL,
                p_event_type,
                'user',
                left(p_target_id, 128),
                p_outcome,
                'admin_only',
                jsonb_build_object('reason', left(COALESCE(p_reason, 'unknown'), 128))
            );
        END;
        $$;
        """
    )

    # 4. Exact-match org/store code lookup for declarative MCP config sync
    op.execute(
        """
        CREATE OR REPLACE FUNCTION security_ctx.resolve_org_store_by_code(
            p_org_code text,
            p_store_code text DEFAULT NULL
        )
        RETURNS TABLE (
            organization_id uuid,
            store_id uuid
        )
        LANGUAGE plpgsql
        STABLE
        SECURITY DEFINER
        SET search_path = pg_catalog, security_ctx
        AS $$
        DECLARE
            v_org_id uuid;
            v_store_id uuid := NULL;
        BEGIN
            SELECT o.id INTO v_org_id
            FROM public.organizations o
            WHERE o.code = p_org_code
            LIMIT 1;
            IF v_org_id IS NULL THEN
                RETURN;
            END IF;
            IF p_store_code IS NOT NULL THEN
                SELECT s.id INTO v_store_id
                FROM public.stores s
                WHERE s.organization_id = v_org_id AND s.code = p_store_code
                LIMIT 1;
                IF v_store_id IS NULL THEN
                    RETURN;
                END IF;
            END IF;
            RETURN QUERY SELECT v_org_id, v_store_id;
        END;
        $$;
        """
    )

    op.execute(
        """
        REVOKE ALL ON FUNCTION
            security_ctx.worker_claim_next_job(text, integer, timestamptz) FROM PUBLIC;
        REVOKE ALL ON FUNCTION
            security_ctx.worker_recover_expired_leases(timestamptz, integer, integer) FROM PUBLIC;
        REVOKE ALL ON FUNCTION
            security_ctx.record_preauth_security_event(text, text, text, text) FROM PUBLIC;
        REVOKE ALL ON FUNCTION
            security_ctx.resolve_org_store_by_code(text, text) FROM PUBLIC;

        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_runtime') THEN
                GRANT EXECUTE ON FUNCTION
                    security_ctx.worker_claim_next_job(text, integer, timestamptz) TO app_runtime;
                GRANT EXECUTE ON FUNCTION
                    security_ctx.worker_recover_expired_leases(timestamptz, integer, integer)
                    TO app_runtime;
                GRANT EXECUTE ON FUNCTION
                    security_ctx.record_preauth_security_event(text, text, text, text)
                    TO app_runtime;
                GRANT EXECUTE ON FUNCTION
                    security_ctx.resolve_org_store_by_code(text, text) TO app_runtime;
            END IF;
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'analytics_readonly') THEN
                REVOKE ALL ON ALL FUNCTIONS IN SCHEMA security_ctx FROM analytics_readonly;
            END IF;
        END
        $$;
        """
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS security_ctx.resolve_org_store_by_code(text, text);")
    op.execute(
        "DROP FUNCTION IF EXISTS "
        "security_ctx.record_preauth_security_event(text, text, text, text);"
    )
    op.execute(
        "DROP FUNCTION IF EXISTS "
        "security_ctx.worker_recover_expired_leases(timestamptz, integer, integer);"
    )
    op.execute(
        "DROP FUNCTION IF EXISTS security_ctx.worker_claim_next_job(text, integer, timestamptz);"
    )
    # Restore exact 0009 set_context definition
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

        REVOKE ALL ON FUNCTION
            security_ctx.set_context(uuid, uuid, text, text, uuid, uuid) FROM PUBLIC;
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_runtime') THEN
                GRANT EXECUTE ON FUNCTION
                    security_ctx.set_context(uuid, uuid, text, text, uuid, uuid) TO app_runtime;
            END IF;
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'analytics_readonly') THEN
                REVOKE ALL ON FUNCTION
                    security_ctx.set_context(uuid, uuid, text, text, uuid, uuid)
                    FROM analytics_readonly;
            END IF;
        END
        $$;
        """
    )

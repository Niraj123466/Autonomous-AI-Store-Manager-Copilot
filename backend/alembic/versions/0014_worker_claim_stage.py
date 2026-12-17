"""Preserve job lifecycle_stage in security_ctx.worker_claim_next_job.

Revision ID: 0014_fix_worker_claim_lifecycle_stage
Revises: 0013_legacy_activity_definitions
Create Date: 2026-12-20 17:40:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0014_worker_claim_stage"
down_revision: str | Sequence[str] | None = "0013_legacy_activity_definitions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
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
            v_next_status text;
            v_next_stage text;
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

            IF v_job.lifecycle_stage = 'verification' THEN
                v_next_status := 'verifying';
                v_next_stage := 'verification';
            ELSIF v_job.lifecycle_stage = 'execution' THEN
                v_next_status := 'executing';
                v_next_stage := 'execution';
            ELSE
                v_next_status := 'evaluating';
                v_next_stage := 'eligibility';
            END IF;

            UPDATE public.autonomous_execution_jobs j
            SET status = v_next_status,
                lifecycle_stage = v_next_stage,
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


def downgrade() -> None:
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

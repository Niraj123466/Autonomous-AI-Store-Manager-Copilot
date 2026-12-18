"""Add security_ctx.scheduler_claim_due_triggers for atomic scheduler ticks (Phase 3 C.4).

Revision ID: 0018_workflow_scheduler_ctx
Revises: 0017_workflow_schema_security
Create Date: 2026-12-21 09:10:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0018_workflow_scheduler_ctx"
down_revision: str | Sequence[str] | None = "0017_workflow_schema_security"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE OR REPLACE FUNCTION security_ctx.scheduler_claim_due_triggers(
            p_now timestamptz DEFAULT now(),
            p_limit integer DEFAULT 20,
            p_claim_lease_seconds integer DEFAULT 60
        )
        RETURNS TABLE (
            trigger_id uuid,
            organization_id uuid,
            store_id uuid,
            activity_definition_id uuid,
            workflow_definition_id uuid,
            schedule_cron text,
            schedule_clock_mode text,
            cooldown_seconds integer,
            last_fired_at timestamptz,
            previous_next_fire_at timestamptz,
            default_input_json jsonb
        )
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, security_ctx
        AS $$
        DECLARE
            v_ts timestamptz := COALESCE(p_now, now());
            v_lim integer := GREATEST(1, LEAST(COALESCE(p_limit, 20), 100));
            v_lease integer := GREATEST(10, LEAST(COALESCE(p_claim_lease_seconds, 60), 600));
            v_trig public.workflow_triggers%ROWTYPE;
            v_prev_next timestamptz;
        BEGIN
            FOR v_trig IN
                SELECT wt.*
                FROM public.workflow_triggers wt
                LEFT JOIN public.simulated_clocks sc ON sc.store_id = wt.store_id
                WHERE wt.is_enabled = true
                  AND wt.trigger_type = 'schedule'
                  AND (
                      wt.next_fire_at IS NULL
                      OR (
                          wt.schedule_clock_mode = 'wall_utc'
                          AND wt.next_fire_at <= v_ts
                      )
                      OR (
                          wt.schedule_clock_mode = 'simulated'
                          AND (
                              (
                                  wt.store_id IS NOT NULL
                                  AND wt.next_fire_at <= COALESCE(sc.current_sim_time, v_ts)
                              )
                              OR (wt.store_id IS NULL AND wt.next_fire_at <= v_ts)
                          )
                      )
                  )
                ORDER BY wt.next_fire_at ASC NULLS FIRST, wt.created_at ASC
                LIMIT v_lim
                FOR UPDATE OF wt SKIP LOCKED
            LOOP
                v_prev_next := v_trig.next_fire_at;
                UPDATE public.workflow_triggers
                SET next_fire_at = v_ts + make_interval(secs => v_lease),
                    updated_at = v_ts
                WHERE id = v_trig.id;

                trigger_id := v_trig.id;
                organization_id := v_trig.organization_id;
                store_id := v_trig.store_id;
                activity_definition_id := v_trig.activity_definition_id;
                workflow_definition_id := v_trig.workflow_definition_id;
                schedule_cron := v_trig.schedule_cron;
                schedule_clock_mode := v_trig.schedule_clock_mode;
                cooldown_seconds := v_trig.cooldown_seconds;
                last_fired_at := v_trig.last_fired_at;
                previous_next_fire_at := v_prev_next;
                default_input_json := v_trig.default_input_json;
                RETURN NEXT;
            END LOOP;
        END;
        $$;

        REVOKE ALL ON FUNCTION
            security_ctx.scheduler_claim_due_triggers(timestamptz, integer, integer) FROM PUBLIC;

        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_runtime') THEN
                GRANT EXECUTE ON FUNCTION
                    security_ctx.scheduler_claim_due_triggers(timestamptz, integer, integer)
                    TO app_runtime;
            END IF;
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'analytics_readonly') THEN
                REVOKE ALL ON FUNCTION
                    security_ctx.scheduler_claim_due_triggers(timestamptz, integer, integer)
                    FROM analytics_readonly;
            END IF;
        END
        $$;
        """
    )


def downgrade() -> None:
    op.execute(
        "DROP FUNCTION IF EXISTS "
        "security_ctx.scheduler_claim_due_triggers(timestamptz, integer, integer);"
    )

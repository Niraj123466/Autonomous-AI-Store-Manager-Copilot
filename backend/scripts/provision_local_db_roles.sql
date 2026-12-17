-- Idempotent local development & test role provisioning for Autonomous AI Store Manager.
-- Run as a PostgreSQL superuser/DBA BEFORE running Alembic migrations:
--
--   psql "$MIGRATION_DATABASE_URL" \
--     -v app_runtime_password="'<STRONG_LOCAL_PASSWORD>'" \
--     -v analytics_readonly_password="'<STRONG_LOCAL_PASSWORD>'" \
--     -f backend/scripts/provision_local_db_roles.sql
--
-- Never commit real passwords. Do not run against production/shared databases.
-- Schema/table grants for analytics_readonly are applied separately in Alembic 0011/0012.

\set ON_ERROR_STOP on

DO $$
DECLARE
    v_app_pw text := :app_runtime_password;
    v_ana_pw text := :analytics_readonly_password;
BEGIN
    IF v_app_pw IS NULL OR length(trim(v_app_pw)) = 0 THEN
        RAISE EXCEPTION 'app_runtime_password psql variable must be non-empty.';
    END IF;
    IF v_ana_pw IS NULL OR length(trim(v_ana_pw)) = 0 THEN
        RAISE EXCEPTION 'analytics_readonly_password psql variable must be non-empty.';
    END IF;

    -- 1. Application runtime role (no superuser, no CREATEROLE, no BYPASSRLS)
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_runtime') THEN
        EXECUTE format(
            'CREATE ROLE app_runtime WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD %L',
            v_app_pw
        );
    ELSE
        EXECUTE format(
            'ALTER ROLE app_runtime WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD %L',
            v_app_pw
        );
    END IF;

    -- 2. Isolated analytics read-only role (no superuser, no BYPASSRLS, NOINHERIT, zero app_runtime membership)
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'analytics_readonly') THEN
        EXECUTE format(
            'CREATE ROLE analytics_readonly WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT PASSWORD %L',
            v_ana_pw
        );
    ELSE
        EXECUTE format(
            'ALTER ROLE analytics_readonly WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT PASSWORD %L',
            v_ana_pw
        );
    END IF;

    -- 3. Enforce zero role-membership / role-switching relationship
    IF pg_has_role('analytics_readonly', 'app_runtime', 'MEMBER') THEN
        REVOKE app_runtime FROM analytics_readonly;
    END IF;
    IF pg_has_role('app_runtime', 'analytics_readonly', 'MEMBER') THEN
        REVOKE analytics_readonly FROM app_runtime;
    END IF;
END
$$;


#!/bin/sh
set -eu

: "${APP_RUNTIME_PASSWORD:?APP_RUNTIME_PASSWORD must be set for app_runtime role}"
: "${ANALYTICS_READONLY_PASSWORD:?ANALYTICS_READONLY_PASSWORD must be set for analytics_readonly role}"

psql -v ON_ERROR_STOP=1 \
  --username "$POSTGRES_USER" \
  --dbname "$POSTGRES_DB" \
  -v app_runtime_password="$APP_RUNTIME_PASSWORD" \
  -v analytics_readonly_password="$ANALYTICS_READONLY_PASSWORD" \
  <<'EOSQL'
SELECT set_config('app.init_app_pw', :'app_runtime_password', false);
SELECT set_config('app.init_ana_pw', :'analytics_readonly_password', false);

DO $$
DECLARE
    v_app_pw text := current_setting('app.init_app_pw');
    v_ana_pw text := current_setting('app.init_ana_pw');
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_runtime') THEN
        EXECUTE format(
            'CREATE ROLE app_runtime WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD %L',
            v_app_pw
        );
    END IF;

    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'analytics_readonly') THEN
        EXECUTE format(
            'CREATE ROLE analytics_readonly WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT PASSWORD %L',
            v_ana_pw
        );
    END IF;

    IF pg_has_role('analytics_readonly', 'app_runtime', 'MEMBER') THEN
        REVOKE app_runtime FROM analytics_readonly;
    END IF;
    IF pg_has_role('app_runtime', 'analytics_readonly', 'MEMBER') THEN
        REVOKE analytics_readonly FROM app_runtime;
    END IF;
END
$$;
EOSQL


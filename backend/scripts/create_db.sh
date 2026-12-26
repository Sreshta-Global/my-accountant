#!/usr/bin/env bash
# Creates the database and its two roles on a Postgres server (as a superuser).
#   myacc_owner  owns the schema, runs migrations and the seed script
#   myacc_app    used by the API; not a superuser and not the owner, so row-level security applies to it
#
# Local:   scripts/create_db.sh [dbname]            (uses sudo -u postgres psql)
# Docker/CI: PG_SUPER_URL=postgresql://postgres:postgres@db:5432 scripts/create_db.sh
set -euo pipefail
DB=${1:-my_accountant}

pg() {  # pg <database> <psql args...>
  local db=$1; shift
  if [[ -n "${PG_SUPER_URL:-}" ]]; then psql "$PG_SUPER_URL/$db" "$@"; else sudo -u postgres psql -d "$db" "$@"; fi
}

# Passwords default to the role names (local/dev). Production sets MYACC_OWNER_PASSWORD / MYACC_APP_PASSWORD,
# and running this again with new values changes them.
OWNER_PW=${MYACC_OWNER_PASSWORD:-myacc_owner}
APP_PW=${MYACC_APP_PASSWORD:-myacc_app}
pg postgres -q -o /dev/null -v ON_ERROR_STOP=1 -v owner_pw="$OWNER_PW" -v app_pw="$APP_PW" <<'SQL'
SELECT set_config('myacc.owner_pw', :'owner_pw', false), set_config('myacc.app_pw', :'app_pw', false);
DO $$ BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'myacc_owner') THEN CREATE ROLE myacc_owner LOGIN; END IF;
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'myacc_app') THEN CREATE ROLE myacc_app LOGIN NOSUPERUSER NOBYPASSRLS; END IF;
  EXECUTE format('ALTER ROLE myacc_owner PASSWORD %L', current_setting('myacc.owner_pw'));
  EXECUTE format('ALTER ROLE myacc_app PASSWORD %L', current_setting('myacc.app_pw'));
END $$;
SQL
pg postgres -tc "SELECT 1 FROM pg_database WHERE datname = '$DB'" | grep -q 1 || pg postgres -c "CREATE DATABASE $DB OWNER myacc_owner"
pg "$DB" -c "GRANT USAGE ON SCHEMA public TO myacc_app"
echo "Database $DB ready."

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

pg postgres -v ON_ERROR_STOP=1 <<'SQL'
DO $$ BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'myacc_owner') THEN CREATE ROLE myacc_owner LOGIN PASSWORD 'myacc_owner'; END IF;
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'myacc_app') THEN CREATE ROLE myacc_app LOGIN PASSWORD 'myacc_app' NOSUPERUSER NOBYPASSRLS; END IF;
END $$;
SQL
pg postgres -tc "SELECT 1 FROM pg_database WHERE datname = '$DB'" | grep -q 1 || pg postgres -c "CREATE DATABASE $DB OWNER myacc_owner"
pg "$DB" -c "GRANT USAGE ON SCHEMA public TO myacc_app"
echo "Database $DB ready."

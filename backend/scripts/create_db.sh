#!/usr/bin/env bash
# Creates the database and its two roles on a local Postgres (run as a Postgres superuser).
#   myacc_owner  owns the schema, runs migrations and the seed script
#   myacc_app    used by the API; not a superuser and not the owner, so row-level security applies to it
set -euo pipefail
DB=${1:-my_accountant}
PSQL=${PSQL:-"sudo -u postgres psql"}
$PSQL -v ON_ERROR_STOP=1 <<SQL
DO \$\$ BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'myacc_owner') THEN CREATE ROLE myacc_owner LOGIN PASSWORD 'myacc_owner'; END IF;
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'myacc_app') THEN CREATE ROLE myacc_app LOGIN PASSWORD 'myacc_app' NOSUPERUSER NOBYPASSRLS; END IF;
END \$\$;
SQL
$PSQL -tc "SELECT 1 FROM pg_database WHERE datname = '$DB'" | grep -q 1 || $PSQL -c "CREATE DATABASE $DB OWNER myacc_owner"
$PSQL -d "$DB" -c "GRANT USAGE ON SCHEMA public TO myacc_app"
echo "Database $DB ready."

#!/usr/bin/env bash
# Production start for the API container: roles and database, migrations, then the web server.
# Never runs the demo seed: clients and users are created in the app (or come from a restored backup).
set -euo pipefail
cd /app
until pg_isready -q -d "$PG_SUPER_URL/postgres"; do echo "waiting for database"; sleep 2; done
scripts/create_db.sh
alembic upgrade head
exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers "${API_WORKERS:-2}" \
  --proxy-headers --forwarded-allow-ips='*' --no-server-header

#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CONFIG_FILE="$ROOT_DIR/config/config.json"
SCHEMA_FILE="$ROOT_DIR/db/schema_v9_clean.sql"

if [[ "${1:-}" != "--yes-reset" ]]; then
  echo "Usage: $0 --yes-reset" >&2
  echo "DESTRUCTIVE: drops and rebuilds the SpryteAI public schema." >&2
  exit 2
fi
[[ -f "$CONFIG_FILE" ]] || { echo "Missing $CONFIG_FILE" >&2; exit 1; }
[[ -f "$SCHEMA_FILE" ]] || { echo "Missing $SCHEMA_FILE" >&2; exit 1; }
command -v psql >/dev/null 2>&1 || { echo "psql is required." >&2; exit 1; }

DB_HOST="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["database"].get("host","localhost"))' "$CONFIG_FILE")"
DB_PORT="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["database"].get("port",5432))' "$CONFIG_FILE")"
DB_NAME="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["database"].get("database","spryteai_data"))' "$CONFIG_FILE")"
DB_USER="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["database"].get("user","postgres"))' "$CONFIG_FILE")"
DB_PASS="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["database"].get("password",""))' "$CONFIG_FILE")"
export PGHOST="$DB_HOST" PGPORT="$DB_PORT" PGDATABASE="$DB_NAME" PGUSER="$DB_USER" PGPASSWORD="$DB_PASS"

echo "Target: $PGUSER@$PGHOST:$PGPORT/$PGDATABASE"
if ! psql -X -v ON_ERROR_STOP=1 -Atqc 'SELECT 1' >/dev/null 2>&1; then
  export PGDATABASE=postgres
  if ! psql -X -v ON_ERROR_STOP=1 -Atqc 'SELECT 1' >/dev/null 2>&1; then
    echo "Unable to connect to PostgreSQL with config/config.json credentials." >&2
    exit 1
  fi
  exists="$(psql -X -v ON_ERROR_STOP=1 -Atqc "SELECT 1 FROM pg_database WHERE datname='${DB_NAME//\'/\'\'}'")"
  if [[ "$exists" != "1" ]]; then
    psql -X -v ON_ERROR_STOP=1 -c "CREATE DATABASE \"$DB_NAME\"" >/dev/null
  fi
  export PGDATABASE="$DB_NAME"
fi

psql -X -v ON_ERROR_STOP=1 <<SQL
DROP SCHEMA IF EXISTS public CASCADE;
CREATE SCHEMA public;
SQL
psql -X -v ON_ERROR_STOP=1 -f "$SCHEMA_FILE"
version="$(psql -X -v ON_ERROR_STOP=1 -Atqc "SELECT schema_version FROM schema_meta WHERE singleton=TRUE")"
[[ "$version" == "2026-09-20-clean-v9" ]] || { echo "Unexpected schema marker: $version" >&2; exit 1; }
echo "SpryteAI clean-v9 installed successfully."

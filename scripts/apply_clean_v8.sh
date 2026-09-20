#!/usr/bin/env bash
set -euo pipefail

# SpryteAI clean-v8 destructive reset helper.
# Reads PostgreSQL settings from config/config.json.
# If the configured database does not exist yet, it creates it first when
# the configured PostgreSQL role has CREATEDB (or superuser) privileges.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
CONFIG_PATH="${SPRYTEAI_CONFIG:-${ROOT_DIR}/config/config.json}"
RESET_SQL="${ROOT_DIR}/db/reset_pre_release_v8.sql"

usage() {
  echo "Usage: $0 --yes-reset [database-name]"
  echo ""
  echo "DESTRUCTIVE: resets the SpryteAI database schema and rebuilds clean-v8."
  echo "If the target database does not exist, the script will create it when"
  echo "the configured PostgreSQL role has permission to create databases."
  echo ""
  echo "Connection credentials are read from:"
  echo "  ${CONFIG_PATH}"
}

if [[ "${1:-}" != "--yes-reset" ]]; then
  usage
  exit 2
fi

for cmd in python3 psql; do
  if ! command -v "$cmd" >/dev/null 2>&1; then
    echo "ERROR: Required command '$cmd' was not found in PATH." >&2
    exit 127
  fi
done

if [[ ! -f "$CONFIG_PATH" ]]; then
  echo "ERROR: SpryteAI config not found: $CONFIG_PATH" >&2
  exit 2
fi

if [[ ! -f "$RESET_SQL" ]]; then
  echo "ERROR: Reset SQL not found: $RESET_SQL" >&2
  exit 2
fi

config_value() {
  local key="$1"
  python3 - "$CONFIG_PATH" "$key" <<'PY'
import json
import sys

path, key = sys.argv[1], sys.argv[2]
with open(path, "r", encoding="utf-8") as fh:
    data = json.load(fh)

db = data.get("database") or {}
value = db.get(key)

if key == "port" and (value is None or value == ""):
    value = 5432

if value is None or value == "":
    print(f"Missing database.{key} in {path}", file=sys.stderr)
    raise SystemExit(3)

print(value, end="")
PY
}

export PGHOST="${PGHOST:-$(config_value host)}"
export PGPORT="${PGPORT:-$(config_value port)}"
export PGUSER="${PGUSER:-$(config_value user)}"
export PGPASSWORD="${PGPASSWORD:-$(config_value password)}"
CONFIG_DATABASE="$(config_value database)"
TARGET_DATABASE="${2:-${PGDATABASE:-$CONFIG_DATABASE}}"

case "$TARGET_DATABASE" in
  postgres|template0|template1)
    echo "ERROR: Refusing to destructively reset PostgreSQL system database '$TARGET_DATABASE'." >&2
    exit 2
    ;;
esac

echo "SpryteAI clean-v8 database target:"
echo "  Host:     ${PGHOST}:${PGPORT}"
echo "  Database: ${TARGET_DATABASE}"
echo "  User:     ${PGUSER}"
echo "  Config:   ${CONFIG_PATH}"
echo ""

# Connect to PostgreSQL through the standard maintenance database first. This
# works even when SpryteAI's target database has never been created.
echo "Verifying PostgreSQL server connection..."
CONNECTED_ROLE="$(psql -X -d postgres -v ON_ERROR_STOP=1 -Atqc "SELECT current_user;")"
echo "Connected to PostgreSQL as ${CONNECTED_ROLE}"

DB_EXISTS="$(psql -X -d postgres -v ON_ERROR_STOP=1 -v target_db="$TARGET_DATABASE" -At <<'SQL'
SELECT CASE WHEN EXISTS (
    SELECT 1 FROM pg_database WHERE datname = :'target_db'
) THEN 'yes' ELSE 'no' END;
SQL
)"

if [[ "$DB_EXISTS" != "yes" ]]; then
  echo "Database '${TARGET_DATABASE}' does not exist."
  CAN_CREATE="$(psql -X -d postgres -v ON_ERROR_STOP=1 -Atqc "SELECT CASE WHEN rolsuper OR rolcreatedb THEN 'yes' ELSE 'no' END FROM pg_roles WHERE rolname = current_user;")"

  if [[ "$CAN_CREATE" != "yes" ]]; then
    echo "ERROR: PostgreSQL role '${PGUSER}' cannot create databases." >&2
    echo "Create it once with a PostgreSQL admin, then rerun this script:" >&2
    printf "  CREATE DATABASE %q OWNER %q;\n" "$TARGET_DATABASE" "$PGUSER" >&2
    exit 1
  fi

  echo "Creating database '${TARGET_DATABASE}' owned by ${PGUSER}..."
  psql -X -d postgres -v ON_ERROR_STOP=1 -v target_db="$TARGET_DATABASE" <<'SQL'
SELECT format('CREATE DATABASE %I', :'target_db')
WHERE NOT EXISTS (
    SELECT 1 FROM pg_database WHERE datname = :'target_db'
);
\gexec
SQL
fi

echo "Verifying target database..."
CONNECTED_AS="$(psql -X -d "$TARGET_DATABASE" -v ON_ERROR_STOP=1 -Atqc "SELECT current_user || '@' || current_database();")"
echo "Connected as ${CONNECTED_AS}"

echo "Resetting SpryteAI schema..."
psql -X -d "$TARGET_DATABASE" -v ON_ERROR_STOP=1 -f "$RESET_SQL"

echo "Verifying clean-v8 marker..."
INSTALLED_SCHEMA="$(psql -X -d "$TARGET_DATABASE" -v ON_ERROR_STOP=1 -Atqc "SELECT schema_version FROM public.schema_meta WHERE singleton=TRUE;")"
if [[ "$INSTALLED_SCHEMA" != "2026-09-20-clean-v8.1" ]]; then
  echo "ERROR: Reset completed without the expected clean-v8 schema marker." >&2
  echo "Database reported: ${INSTALLED_SCHEMA:-<none>}" >&2
  exit 1
fi
echo "Verified schema: $INSTALLED_SCHEMA"

# PokéNav replaces these legacy user-facing command surfaces.
rm -f "${ROOT_DIR}/cogs/commands/TrainerCommands.py" \
      "${ROOT_DIR}/cogs/commands/BankCommands.py"
rm -rf "${ROOT_DIR}/cogs/commands/__pycache__"

echo ""
echo "Clean-v8 applied successfully."
echo "Restart SpryteAI, sync commands, then run /pokenav setup."

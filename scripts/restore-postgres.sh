#!/usr/bin/env bash
set -euo pipefail

backup_file="${1:?Usage: restore-postgres.sh <backup-file> <new-target-database> [source-url]}"
target_database="${2:?Usage: restore-postgres.sh <backup-file> <new-target-database> [source-url]}"
source_url="${3:-${BACKEND_DATABASE_URL:-}}"

if [[ ! -f "$backup_file" ]]; then
  echo "Backup file not found: $backup_file" >&2
  exit 1
fi
if [[ ! "$target_database" =~ ^[A-Za-z_][A-Za-z0-9_]{0,62}$ ]]; then
  echo "Target database name is invalid" >&2
  exit 1
fi
if [[ -z "$source_url" ]]; then
  echo "BACKEND_DATABASE_URL or an explicit source URL is required" >&2
  exit 1
fi

source_url="${source_url/postgresql+asyncpg:/postgresql:}"
source_database="${source_url##*/}"
if [[ "$target_database" == "$source_database" ]]; then
  echo "Target database must differ from the source database" >&2
  exit 1
fi
postgres_url="${source_url%/*}/postgres"
target_url="${source_url%/*}/$target_database"

existing="$(psql "$postgres_url" --tuples-only --no-align \
  --command="SELECT 1 FROM pg_database WHERE datname = '$target_database'")"
if [[ "${existing//[[:space:]]/}" == "1" ]]; then
  echo "Target database already exists; choose a new validation name" >&2
  exit 1
fi

psql "$postgres_url" --set=ON_ERROR_STOP=1 \
  --command="CREATE DATABASE \"$target_database\""
pg_restore --exit-on-error --no-owner --no-privileges --dbname="$target_url" "$backup_file"
echo "Backup restored into new validation database: $target_database"

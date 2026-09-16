#!/usr/bin/env bash
set -euo pipefail

env_file="${STAGING_ENV_FILE:-.env.staging}"
compose=(docker compose --env-file "$env_file" -f docker-compose.staging.yml)
requested_image_tag="${IMAGE_TAG:-}"
requested_app_version="${APP_VERSION:-}"
requested_git_sha="${GIT_SHA:-}"

if [[ ! -f "$env_file" ]]; then
  echo "Missing deployment-only environment file: $env_file" >&2
  exit 1
fi

# The deploy host receives these values from its secret/deployment manager.
set -a
# shellcheck disable=SC1090
source "$env_file"
set +a

[[ -n "$requested_image_tag" ]] && IMAGE_TAG="$requested_image_tag"
[[ -n "$requested_app_version" ]] && APP_VERSION="$requested_app_version"
[[ -n "$requested_git_sha" ]] && GIT_SHA="$requested_git_sha"

if [[ "${APP_ENV:-}" != "staging" ]]; then
  echo "Refusing deployment: APP_ENV must be staging" >&2
  exit 1
fi
if [[ ! "${IMAGE_TAG:-}" =~ ^[0-9a-f]{40}$ ]]; then
  echo "Refusing deployment: IMAGE_TAG must be a 40-character git SHA" >&2
  exit 1
fi

backup_dir="${STAGING_BACKUP_DIR:-/var/backups/allwashing}"
mkdir -p "$backup_dir"
backup_file="$backup_dir/allwashing-${IMAGE_TAG}-$(date -u +%Y%m%dT%H%M%SZ).dump"

echo "Starting private PostgreSQL and Redis"
"${compose[@]}" up -d --wait postgres redis

echo "Creating backup before migration"
"${compose[@]}" exec -T postgres sh -c \
  'PGPASSWORD="$POSTGRES_PASSWORD" pg_dump --format=custom --no-owner --no-privileges --username="$POSTGRES_USER" --dbname="$POSTGRES_DB"' \
  >"$backup_file"
test -s "$backup_file"
echo "Backup verified: $backup_file"

echo "Running the single migration job"
"${compose[@]}" run --rm migration

echo "Starting immutable application services"
"${compose[@]}" up -d --wait backend worker web mobile-web wash-gateway proxy

if [[ -n "${STAGING_API_URL:-}" ]]; then
  STAGING_API_URL="$STAGING_API_URL" \
  STAGING_CUSTOMER_URL="${STAGING_CUSTOMER_URL:?STAGING_CUSTOMER_URL is required when smoke testing}" \
  STAGING_ADMIN_URL="${STAGING_ADMIN_URL:?STAGING_ADMIN_URL is required when smoke testing}" \
  ./scripts/staging-smoke.sh
else
  echo "Deployment started; smoke test deferred because STAGING_API_URL is not set"
fi

"${compose[@]}" ps

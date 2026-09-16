#!/usr/bin/env bash
set -euo pipefail

previous_sha="${1:?Usage: rollback-staging.sh <previous-40-char-git-sha> [env-file]}"
env_file="${2:-${STAGING_ENV_FILE:-.env.staging}}"
if [[ ! "$previous_sha" =~ ^[0-9a-f]{40}$ ]]; then
  echo "Previous image tag must be a 40-character git SHA" >&2
  exit 1
fi

IMAGE_TAG="$previous_sha" APP_VERSION="$previous_sha" GIT_SHA="$previous_sha" \
  docker compose --env-file "$env_file" -f docker-compose.staging.yml \
  up -d --wait backend worker web mobile-web wash-gateway proxy

echo "Application services rolled back to immutable image $previous_sha"
echo "Database schema was not downgraded; use a reviewed forward fix or restore validation runbook."

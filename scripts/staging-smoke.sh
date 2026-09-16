#!/usr/bin/env bash
set -euo pipefail

: "${STAGING_API_URL:?STAGING_API_URL is required}"
: "${STAGING_CUSTOMER_URL:?STAGING_CUSTOMER_URL is required}"
: "${STAGING_ADMIN_URL:?STAGING_ADMIN_URL is required}"

api_url="${STAGING_API_URL%/}"

check_json_status() {
  local url="$1"
  local expected="$2"
  local body
  body="$(curl --fail --silent --show-error --retry 3 --retry-delay 2 --max-time 15 "$url")"
  printf '%s\n' "$body" | grep -Fq "\"status\":\"$expected\"" || {
    echo "Unexpected status from $url" >&2
    exit 1
  }
}

check_json_status "$api_url/health" ok
check_json_status "$api_url/ready" ready
curl --fail --silent --show-error --retry 3 --retry-delay 2 --max-time 15 \
  "$api_url/version" | grep -Fq '"git_sha"'
curl --fail --silent --show-error --retry 3 --retry-delay 2 --max-time 15 \
  "$STAGING_CUSTOMER_URL" >/dev/null
curl --fail --silent --show-error --retry 3 --retry-delay 2 --max-time 15 \
  "$STAGING_ADMIN_URL" >/dev/null

echo "Staging smoke passed: health, readiness, version, customer, admin"

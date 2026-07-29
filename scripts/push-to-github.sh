#!/usr/bin/env bash
set -euo pipefail

REMOTE_URL="${1:-https://github.com/trepyrik/AllWashing.git}"

if [[ -n "$(git status --porcelain)" ]]; then
  echo "Working tree is not clean. Commit or discard local changes first." >&2
  exit 1
fi

if git remote get-url origin >/dev/null 2>&1; then
  git remote set-url origin "$REMOTE_URL"
else
  git remote add origin "$REMOTE_URL"
fi

git branch -M main
git ls-remote origin >/dev/null

if [[ -n "$(git ls-remote --heads origin main)" ]]; then
  echo "Remote main already contains commits. Refusing to force-push." >&2
  echo "Run git fetch origin and inspect the histories first." >&2
  exit 2
fi

git push -u origin main

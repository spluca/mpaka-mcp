#!/usr/bin/env bash
set -Eeuo pipefail

tag="${1:-}"
shift || true
[[ "$tag" =~ ^mpaka-mcp-v([0-9]+\.[0-9]+\.[0-9]+)$ ]] || {
  echo 'tag must match mpaka-mcp-vMAJOR.MINOR.PATCH' >&2
  exit 2
}
(($# > 0)) || { echo 'at least one release asset is required' >&2; exit 2; }

version="${BASH_REMATCH[1]}"
response="$(mktemp)"
error="$(mktemp)"
trap 'rm -f "$response" "$error"' EXIT
if gh release view "$tag" --json tagName --jq .tagName >"$response" 2>"$error"; then
  existing_tag="$(<"$response")"
  [[ "$existing_tag" == "$tag" ]] || {
    echo "existing GitHub release points at $existing_tag, expected $tag" >&2
    exit 1
  }
  gh release upload "$tag" "$@" --clobber
elif grep -Eiq 'release not found|HTTP 404|404 Not Found' "$error"; then
  gh release create "$tag" "$@" \
    --verify-tag \
    --generate-notes \
    --title "mpaka-mcp $version"
else
  cat "$error" >&2
  exit 1
fi

#!/usr/bin/env bash
set -Eeuo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
helper="$root/scripts/mcp-github-release.sh"
[[ -f "$helper" ]] || { echo 'MCP GitHub release helper is missing' >&2; exit 1; }

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
mkdir -p "$tmp/bin"
cat > "$tmp/bin/gh" <<'GH'
#!/usr/bin/env bash
set -Eeuo pipefail
printf '%s\n' "$*" >> "$GH_CALL_LOG"
case "$GH_SCENARIO:$1:$2" in
  missing:release:view)
    echo 'release not found' >&2
    exit 1
    ;;
  existing:release:view)
    printf '%s\n' "$GH_EXISTING_TAG"
    ;;
  mismatch:release:view)
    printf '%s\n' 'v0.0.1'
    ;;
  api-error:release:view)
    echo 'GitHub API unavailable' >&2
    exit 1
    ;;
  api-error:release:create)
    echo 'GitHub API unavailable' >&2
    exit 1
    ;;
  *)
    exit 0
    ;;
esac
GH
chmod +x "$tmp/bin/gh"

asset="$tmp/manifest.json"
printf '{}\n' > "$asset"
tag='mpaka-mcp-v0.3.2'

run_helper() {
  GH_CALL_LOG="$tmp/calls" \
  GH_SCENARIO="$1" \
  GH_EXISTING_TAG="$2" \
  PATH="$tmp/bin:$PATH" \
    bash "$helper" "$tag" "$asset"
}

run_helper missing ''
grep -Fq "release view $tag --json tagName --jq .tagName" "$tmp/calls"
grep -Fq "release create $tag $asset --verify-tag --generate-notes --title mpaka-mcp 0.3.2" "$tmp/calls"

: > "$tmp/calls"
run_helper existing "$tag"
grep -Fq "release upload $tag $asset --clobber" "$tmp/calls"
if grep -Fq 'release create ' "$tmp/calls"; then
  echo 'existing release was recreated' >&2
  exit 1
fi

: > "$tmp/calls"
if run_helper mismatch 'v0.0.1' >/dev/null 2>&1; then
  echo 'helper accepted a release for a different tag' >&2
  exit 1
fi
if grep -Eq 'release (create|upload) ' "$tmp/calls"; then
  echo 'helper modified a release for a different tag' >&2
  exit 1
fi

: > "$tmp/calls"
if run_helper api-error '' >/dev/null 2>&1; then
  echo 'helper hid a GitHub API failure' >&2
  exit 1
fi
if grep -Eq 'release (create|upload) ' "$tmp/calls"; then
  echo 'helper attempted a write after a GitHub API failure' >&2
  exit 1
fi

echo 'MCP GitHub release helper tests passed'

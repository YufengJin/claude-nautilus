#!/usr/bin/env bash
# Run `claude plugin validate --strict` over both manifests, tolerating no warnings.
#
# Pointed at the repo root the CLI validates the marketplace entry; pointed at
# plugins/nautilus it finds plugin.json with no marketplace beside it and descends
# into commands/, agents/ and skills/, parsing every frontmatter block. That
# descent is why the marketplace manifest lives at the repo root.
#
# Usage: validate_manifests.sh [repo-root]   (default: the repo this script is in)

set -uo pipefail

REPO_ROOT="${1:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)}"
PLUGIN_DIR="$REPO_ROOT/plugins/nautilus"

if ! command -v claude >/dev/null 2>&1; then
  echo "FAIL claude CLI not found; install with: npm install -g @anthropic-ai/claude-code" >&2
  exit 1
fi

if [ ! -f "$PLUGIN_DIR/.claude-plugin/plugin.json" ]; then
  echo "FAIL no plugin manifest at $PLUGIN_DIR/.claude-plugin/plugin.json" >&2
  exit 1
fi
if [ ! -f "$REPO_ROOT/.claude-plugin/marketplace.json" ]; then
  echo "FAIL no marketplace manifest at $REPO_ROOT/.claude-plugin/marketplace.json" >&2
  exit 1
fi

status=0

check() {
  local label="$1" target="$2" out rc
  echo "== $label"
  out="$(claude plugin validate "$target" --strict 2>&1)"
  rc=$?
  echo "$out"
  if [ $rc -ne 0 ]; then
    echo "FAIL $label (exit $rc)" >&2
    status=1
  fi
}

# Plugin first: it is the target that descends into the components, so its
# output is the one worth reading when something is wrong.
check "plugin manifest (descends into commands, agents, skills)" "$PLUGIN_DIR"
check "marketplace manifest" "$REPO_ROOT"

exit $status

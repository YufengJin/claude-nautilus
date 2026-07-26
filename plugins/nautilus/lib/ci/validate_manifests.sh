#!/usr/bin/env bash
# Run `claude plugin validate --strict` over both manifests.
#
# --strict promotes warnings to errors, which is what we want everywhere except
# one place: it warns that plugin.json declares no "version". That omission is
# deliberate. With no version key, Claude Code falls back to the git commit SHA,
# so installed copies track the branch. Pinning a version means users receive no
# updates until someone remembers to bump it -- the previous manifest said
# "0.1.0" for the plugin's entire lifetime and nobody ever got an update.
#
# So: everything strict, minus that single known warning. Any other warning, and
# every error, fails the build.
#
# Usage: validate_manifests.sh [repo-root]   (default: the current directory)

set -uo pipefail

REPO_ROOT="${1:-$(pwd)}"
PLUGIN_DIR="$REPO_ROOT/plugins/nautilus"
TOLERATED='version: No version specified'

if ! command -v claude >/dev/null 2>&1; then
  echo "FAIL claude CLI not found; install with: npm install -g @anthropic-ai/claude-code" >&2
  exit 1
fi

status=0

check() {
  local label="$1" target="$2" out
  echo "== $label"
  out="$(claude plugin validate "$target" --strict 2>&1)"
  local rc=$?
  echo "$out"

  if [ $rc -eq 0 ]; then
    return 0
  fi

  # Any hard error is fatal regardless of what the warnings say. Match the
  # summary line specifically -- the failure banner itself contains the word
  # "errors" ("--strict treats warnings as errors").
  if grep -qE 'Found [0-9]+ error' <<<"$out"; then
    echo "FAIL $label reported an error" >&2
    status=1
    return 0
  fi

  # Otherwise the failure was warnings-promoted-to-errors. Tolerate it only if
  # every reported item is the deliberate missing-version warning.
  local unexpected
  unexpected="$(grep -F '❯ ' <<<"$out" | grep -vF "$TOLERATED" || true)"
  if [ -n "$unexpected" ]; then
    echo "FAIL $label reported warnings other than the deliberate missing version:" >&2
    echo "$unexpected" >&2
    status=1
    return 0
  fi

  echo "ok   $label (only the deliberate missing-version warning)"
}

check "plugin manifest" "$PLUGIN_DIR"
check "marketplace manifest" "$REPO_ROOT"

exit $status

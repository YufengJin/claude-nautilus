#!/usr/bin/env bash
# The routing table: does the right skill fire on a prompt that names no path?
# Why the prompts are deictic, and how to read a row: README.md beside this file.
#
# Usage: run.sh [trials] [tag] [plugin-dir]
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TRIALS="${1:-2}"
TAG="${2:-run}"
PLUGIN="${3:-$HERE/../../plugins/nautilus}"
OUT="$HERE/out"; mkdir -p "$OUT"

# Staged outside the repo: a fixture in-tree lets a NONE run find the plugin
# through an ancestor path and invalidates the control.
STAGE="$(mktemp -d "${TMPDIR:-/tmp}/nautilus-routing-XXXXXX")"
trap 'rm -rf "$STAGE"' EXIT
cp -r "$HERE/fixtures/." "$STAGE/"

# $BAND keeps the two tables' output files apart; both reuse the same fixtures.
BAND=plain

row() { # case expected prompt
  local case="$1" expected="$2" prompt="$3" t
  for t in $(seq 1 "$TRIALS"); do
    python3 "$HERE/probe.py" "$case:$expected" "$STAGE/$case" "$PLUGIN" "$prompt" \
      > "$OUT/$BAND-$case-$TAG-t$t.txt" 2>&1 &
  done
}

case "${TABLE:-both}" in
  plain|both)
    BAND=plain
    #   fixture   expected skill      prompt
    row c1 dockerize-repo    "Get this repo running on the GPU."
    row c2 package-benchmark "Wire up an evaluation entry point for this simulator."
    row c3 serve-policy      "Serve this checkpoint so a simulator can query it."
    row c4 cross-eval        "Evaluate this policy on that benchmark."
    row c5 train-policy      "Fine-tune this policy on my dataset."
    ;;
esac

# The boundary table: each prompt sits on a border, phrased in the vocabulary
# of the neighbour that must NOT win. A MISROUTED row means the skill that fired
# over-reaches; fix its description, not the prompt.
case "${TABLE:-both}" in
  boundary|both)
    BAND=boundary
    #   fixture expected           prompt                                        loses to
    row c1 dockerize-repo    "Build a container for this simulator."           # package-benchmark
    row c2 package-benchmark "Make this simulator scoreable by an outside policy."  # cross-eval
    row c3 serve-policy      "Expose this checkpoint on a port."               # cross-eval
    row c4 cross-eval        "Tell me how well this policy does on that benchmark."  # package-benchmark
    row c5 train-policy      "This policy has no loader for my data. Make it fit."   # serve-policy
    ;;
esac
wait

for f in "$OUT"/*-"$TAG"-*.txt; do echo "----- $(basename "$f")"; cat "$f"; done

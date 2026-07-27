#!/usr/bin/env bash
# The routing table: does the right skill fire on a prompt that names no path?
#
# Every row is deliberately *deictic* -- "this policy", "that benchmark", "my
# dataset". A prompt with paths in it is not a test of routing, it is a test of
# obedience; the plugin already passed that and still failed the real thing.
# Each fixture directory's contents are the only clue to what the pronoun means,
# so a row passes only if the model looked before it routed.
#
# The negative control matters as much as the rows. Run with a plugin of NONE
# and the model explores the directory and finds the paths by itself. Any
# version of this plugin that stops to ask has made the model worse than having
# no plugin, which is the defect this table exists to catch.
#
# Usage: run.sh [trials] [tag] [plugin-dir]
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TRIALS="${1:-2}"
TAG="${2:-run}"
PLUGIN="${3:-$HERE/../../plugins/nautilus}"
OUT="$HERE/out"; mkdir -p "$OUT"

# Fixtures are STAGED OUTSIDE THE REPO before anything runs, and this is not
# tidiness. Every host walks up from the working directory looking for skill
# directories, so a fixture sitting inside this repo can discover the very
# plugin under test through an ancestor path. That silently invalidates the
# `NONE` control -- observed: a no-plugin run opened `nautilus-router` anyway
# and then complained the skill was unavailable. A control that loads the thing
# it is controlling for measures nothing.
STAGE="$(mktemp -d "${TMPDIR:-/tmp}/nautilus-routing-XXXXXX")"
trap 'rm -rf "$STAGE"' EXIT
cp -r "$HERE/fixtures/." "$STAGE/"

# $BAND distinguishes the two tables in the output filenames. Both reuse the
# same five fixtures, so without it the boundary run silently overwrites the
# plain run's results and the comparison that matters disappears.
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

# The boundary table. Every prompt above sits comfortably inside one skill's
# territory, so the table passes as long as six descriptions are roughly
# right. These five sit deliberately ON a border, phrased with the vocabulary
# of the neighbour that must NOT win.
#
# This is what catches a description that has quietly grown. A skill claiming
# a little of its neighbour's ground still passes the plain table -- its own
# row keeps firing -- and shows up only here, as MISROUTED to a named skill.
# Reading a MISROUTED row: the skill that fired is the one whose description
# over-reaches, and its description is the fix, not the prompt.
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

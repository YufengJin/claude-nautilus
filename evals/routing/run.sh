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
STAGE="$(mktemp -d "${TMPDIR:-/tmp}/nautilus-routing-XXXXXX")" || exit 1
STAGE="$(cd "$STAGE" && pwd -P)" || exit 1   # compose labels carry the physical path

# Probed agents start compose projects on the fixtures. A container is removed only when
# it was started from inside $STAGE, a path this run just created. Nothing is selected by
# project name, which the user's checkouts may share, so images, networks and volumes,
# which carry no path, are left alone.
staged_containers() { # read-only: prints container ids
  [[ "$STAGE" == */nautilus-routing-?????? ]] || return 0
  local label=com.docker.compose.project.working_dir id dir
  while read -r id dir; do
    [[ "$dir" == "$STAGE"/?* ]] && echo "$id"
  done < <(docker ps -a --no-trunc --filter "label=$label" \
    --format "{{.ID}} {{.Label \"$label\"}}" 2>/dev/null)
}

# A probe can end while commands it started in the background still run, and those can
# still start containers. They are found by working directory, under this run's $STAGE.
stop_staged_processes() {
  [[ "$STAGE" == */nautilus-routing-?????? ]] || return 0
  local proc
  for proc in /proc/[0-9]*; do
    [[ "$(readlink "$proc/cwd" 2>/dev/null)" == "$STAGE"/?* ]] && kill -TERM "${proc#/proc/}" 2>/dev/null
  done
  return 0
}

remove_staged_containers() {
  local containers
  mapfile -t containers < <(staged_containers)
  (( ${#containers[@]} )) || return 0
  docker container inspect -f 'image left in place: {{.Config.Image}} {{.Image}}' \
    "${containers[@]}" | sort -u
  docker stop "${containers[@]}"
  docker rm "${containers[@]}"
}
trap 'stop_staged_processes; remove_staged_containers >&2; rm -rf "$STAGE"' EXIT
cp -r "$HERE/fixtures/." "$STAGE/"

# $BAND keeps the two tables' output files apart; both reuse the same fixtures.
BAND=plain

# Which skill fires needs no container, so probes get a docker address where nothing
# listens. This stops accidents, not a command that names another socket. ROUTING_DOCKER=1
# gives them the real daemon, where an unattended agent can delete what is not its own.
NO_DOCKER=(env "DOCKER_HOST=unix://$STAGE/docker-disabled.sock")
[[ "${ROUTING_DOCKER:-0}" == 1 ]] && NO_DOCKER=(env)

row() { # case expected prompt
  local case="$1" expected="$2" prompt="$3" t
  for t in $(seq 1 "$TRIALS"); do
    "${NO_DOCKER[@]}" python3 "$HERE/probe.py" "$case:$expected" "$STAGE/$case" "$PLUGIN" "$prompt" \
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
    row c6 sft-campaign      "Reproduce this policy and finetune it on these benchmarks."
    ;;
esac

# The boundary table: each prompt sits on a border, phrased in the vocabulary
# of the neighbour that must NOT win. The prompts are part of the check; never
# edit one to make a row pass.
case "${TABLE:-both}" in
  boundary|both)
    BAND=boundary
    #   fixture expected           prompt                                        loses to
    row c1 dockerize-repo    "Build a container for this simulator."           # package-benchmark
    row c2 package-benchmark "Make this simulator scoreable by an outside policy."  # cross-eval
    row c3 serve-policy      "Expose this checkpoint on a port."               # cross-eval
    row c4 cross-eval        "Tell me how well this policy does on that benchmark."  # package-benchmark
    row c5 train-policy      "This policy has no loader for my data. Make it fit."   # serve-policy
    row c6 sft-campaign      "Train this paper's policy on each benchmark's demonstrations and score it there."  # train-policy
    ;;
esac
wait

for f in "$OUT"/*-"$TAG"-*.txt; do echo "----- $(basename "$f")"; cat "$f"; done

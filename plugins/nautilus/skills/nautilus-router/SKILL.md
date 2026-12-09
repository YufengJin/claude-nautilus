---
name: nautilus-router
description: >-
  Entry point for nautilus, the robot-learning toolkit: names every nautilus skill, carries
  the rules that hold across all of them, and says how to query the image registry. Use at the
  start of any task involving a robot-learning repo, a simulation benchmark, a GPU container
  image, a policy server or a policy evaluation, including when the user only names a repo
  such as LIBERO, ManiSkill or openpi, and whenever it is unclear which nautilus skill
  applies.
---

# Nautilus router

Nautilus takes a GPU robot-learning repo from clone to a reproducible evaluation. This file
picks the skill; the skill does the work. **Open the skill it points you to in this same
turn**: routing is done when that skill is open, not when you have a question to ask.

## Standing rules

These hold in every nautilus skill, on every host.

- **Never fabricate results.** Never invent, edit, filter or replay benchmark output; never
  touch success predicates, task definitions, trial accounting, initial-state sampling or
  metric reporting. Report the failure; a manufactured pass is not a result.
- **Ignore the repo's own transport library** (e.g. `openpi_client`). Do not open one to
  judge compatibility or wire against it. `policy-websocket` is mandatory on both ends and
  its interoperability is tested, not inferred.
- **Hands off the user's containers.** Never assume a familiar name is yours or reusable;
  never exec into, stop, kill or remove a container this session did not create. On a
  collision, pick another name. Give every `docker compose` lifecycle command an explicit
  `-p <project>` that no other checkout uses.
- **Keep long output in a file.** A build, install, smoke, training or evaluation command
  writes to a log file; read the evidence from that file.

## When a check fails

This holds in every nautilus skill; each adds only its own stop conditions, limits and the
evidence to record.

Read the evidence, form your own diagnosis, change one thing, re-run the same check. Never
change the check. If it still fails within the step's limits, report the stage, the evidence
and what was tried.

## Resolve the target from disk, never by asking

Most requests name no path ("fine-tune **this** policy on **my** dataset"); each is
answerable by looking.

Look once, in one turn: run `bash "${CLAUDE_PLUGIN_ROOT}/skills/nautilus-router/scripts/look.sh"`
in the working directory, then open the skill; route on its output, READMEs' opening lines
included. A directory holding `*.hdf5`, `*.zarr`, `data/chunk-*`, `meta/info.json` or
`snapshots/` is the dataset. One holding `checkpoints/` or `*.safetensors`, or named like
openpi / openvla / lerobot / act, is the policy. One holding `envs/` or `tasks/`, or whose
dependency files name MuJoCo, Isaac or SAPIEN, is the benchmark.
If exactly one candidate of a kind is present, that is the referent — say which paths you
chose and carry on.

**A missing, vague or oddly shaped argument is never a reason to stop.** Route on what you
can see, open the skill, and let the skill ask for what it still needs at the point it
actually needs it. Only genuine ambiguity that survives looking (two policy repos, no
dataset) is worth a question, and even then name the candidates rather than asking an open
one.

## Skills — reach for one when

<!-- BEGIN skill-inventory: scripts/skill_inventory.py -->
- `dockerize-repo` — a repo must run headless in a container, when CUDA, EGL…
- `package-benchmark` — dockerize-repo has classified a repo as a benchmark, IL or RL…
- `serve-policy` — a checkpoint must answer a simulator or a robot over a socket…
- `train-policy` — a policy must be fitted to new data, when a repo has a working…
- `cross-eval` — a policy and a benchmark in different repos or containers must…
- `sft-campaign` — asked to "reproduce X and finetune it on Y/Z" or "SFT this…
<!-- END skill-inventory -->

Users can also type `/nautilus:dockerize`, `/nautilus:benchmark`, `/nautilus:serve`,
`/nautilus:train` or `/nautilus:eval` to open that job's skill (`/nautilus:eval` prepares
both trees already on disk and clones none), and `/nautilus:registry` or `/nautilus:help`.

## Routing

```
dockerize-repo --+- classified benchmark -> package-benchmark -+
                 +- classified policy ----> serve-policy ------+-> cross-eval
```

"Set up", "install", "containerize" and "get X running" start at `dockerize-repo` even when
the goal is really evaluation; its classification picks the next stage. Two repos means two
first stages, run concurrently. `train-policy` branches off a built container.

Train, serve and eval requests go **straight to their own skill**, which makes this check with
the repo open. `package-benchmark`, `serve-policy` and `train-policy` start on a repo only once
`dockerize-repo` has **finished** with it: its *Records* check holds and none of its commands is
still running. Otherwise the conversation goes back to `dockerize-repo`, and a subagent given
only the later stage reports what is missing and stops.

A request that spans the whole graph — "reproduce policy X and finetune it on benchmark(s)
Y", a policy that exists only as a paper, a full-vs-LoRA comparison across pairs — opens
`sft-campaign`, which owns the stages no worker skill covers and delegates the rest back into
this graph. One known dataset
into one known trainer is still `train-policy`, not a campaign.

When two skills fit, take the earlier stage in the graph. When none obviously fits but the
task is clearly robot-learning, open `dockerize-repo`: classification is its first step.

## Delegation

The conversation that took the request orchestrates. When the request needs one stage, work
it there; when it needs several, delegate each stage to its own subagent, independent ones at
the same time. A stage *Routing* sends the conversation back to, such as `dockerize-repo`,
counts as one. Nesting is permitted. Where a stage cannot have a subagent, work it in the
current context, to the same criteria. `sft-campaign` says when a whole campaign is delegated.
A turn whose answer needs a delegated stage ends only after that stage's subagent has
reported, and its reply carries that report.

Each stage's receipt names the context that ran it: `subagent`, or `main` for the
conversation that took the request.

Pass a subagent paths, never findings, plus the standing rules, the failure rule above and
the source-pin rule below.
Every value it reports is one it read from disk or measured itself.

## The source pin

Before work on a benchmark's tree, or with its dataset, look the benchmark up by that tree's
remote or by name. On a hit, compare the benchmark's tree, never a separate policy repo, with
that entry's `github` and `commit`:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/skills/package-benchmark/scripts/check_source_pin.py" \
    --repo <benchmark tree> --expect-remote <github> --expect-commit <commit>
```

- **match** — continue.
- **absent** (no readable `.git`) — warn, continue with the tree as mounted.
- **differ** — stop, report both values and ask which tree is wanted. A subagent stops and
  returns both values; the conversation that took the request asks.

Anything else it prints is a failed check. Record the outcome where the skill keeps its
records, and report it. With no entry, or no benchmark tree here, there is nothing to
compare: say so, never `match`. Never re-clone, reset or delete a tree to resolve a mismatch.

## The registry

The registry of verified benchmark images is an MCP server named `nautilus`, not a file. Call
`list_benchmarks`, `lookup_benchmark` and `get_benchmark_spec`, matching the trailing name
(hosts prefix differently). Never read `mcp/nautilus/data/*.yaml` instead. It indexes
benchmarks only; there is no policy registry.

**Not every host exposes it**, and no outcome depends on it. When no such tool is available,
note that once, read the image, commit and spec from the repo itself (`.nautilus/`,
`history.md`), and record where each came from. A miss means unregistered, not unsupported:
every negative carries a `reason` — read it, then carry on.

Before relying on an entry:

- When `match_type` starts with `fuzzy`, report it, and the entry's `github` next to the repo
  you were given, before its image is pulled.
- Confirm each field in the spec's `provenance.derived` against the running environment or
  the pinned source, and report any left unconfirmed.

Read `references/registry-tools.md` when an answer is empty, negative, or names a field you
do not know, and `references/host-capabilities.md` when an instruction names a mechanism this
host may lack.

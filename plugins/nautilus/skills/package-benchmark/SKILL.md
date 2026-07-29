---
name: package-benchmark
description: >-
  Gives a simulation benchmark repo a runnable evaluation entry point, a machine-readable
  observation/action spec, and a registry entry. Use when a benchmark has to be evaluated
  by a policy, when its cameras, tasks and action vector must be written down so another
  repo can target them, or when someone asks to "wire up", "add eval to", "package" or
  "register" a simulator repo — even without the words "spec" or "benchmark". Not for
  building the container image itself.
license: MIT
---

# Package a benchmark

A benchmark becomes usable by a policy when three things exist: an evaluation script
speaking the `policy-websocket` protocol, a spec saying exactly what its cameras and
action vector are, and evidence the two agree. This skill produces all three, in the
container `dockerize-repo` built.

**The spec is the product.** The eval script reads it at runtime and the policy side
binds against it, so every field is required and has no default.

## When to use

Use when a repo holds a simulator with tasks and an action space a policy must be
evaluated on, or when a packaged benchmark must be registered. Not for: a repo with no
container yet (`dockerize-repo` first); a policy or training library with no environment
(`serve-policy`, `train-policy`); running an *already packaged* benchmark (`cross-eval`).

## 0 — Preflight

Recompute paths from `<repo>` at each step; no shell variable survives a command.

Bring the container up with `<repo>/docker/docker-compose.headless.yaml` if down, then run
`import <pkg>` inside it. If that file is missing or the import fails, stop and say
`dockerize-repo` must run first — never regenerate `docker/` here. Only services from that
compose file are yours: never exec into, stop or remove a container this session did not
create; on a name collision pick another name.

If `lookup_benchmark` already knows this benchmark, check the tree is the one it
describes:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/skills/package-benchmark/scripts/check_source_pin.py" \
    --repo <repo> --expect-remote <registry github> --expect-commit <registry commit>
```

Exit 0 is a match, or **no `.git`: skip, warn, proceed with the tree as mounted**, which
is usual in a harness. Exit 1 means it diverged: report and stop.

## 1 — Read the repo

Collect from the repo's own markdown: the task identifiers and how they are enumerated,
the control rate, the dataset or checkpoint pointer, any "how to evaluate" prose. These
become the spec and `benchmark.md`. Do not re-probe CUDA, the package manager or the sim
backend — `dockerize-repo` settled those.

If this is (or resembles) LIBERO, RoboCasa, ManiSkill, RoboTwin, loco-mujoco or
DexterousHands, read `references/case-studies.md`: what each actually needed.

## 2 — Classify IL or RL

One decision: does the environment define a reward the repo intends to train on? Read
`references/il-vs-rl.md` first — probes, threshold, and the benchmarks whose answer is
counter-intuitive. Record the evidence; a bare verdict is unauditable.

IL gets a policy-server eval client; RL gets a training script and checkpoint eval, and
IsaacGym is always RL and short-circuits most of this skill. On an RL verdict read
`references/rl-benchmarks.md`.

## 3 — Declare the spec

Introspect the environment **inside the container** on one task, then on a second,
different task, to confirm the answer describes the benchmark and not one scene. Write
`<repo>/.nautilus/benchmark-spec.json`.

Read `references/spec-schema.md` first: every field is required and nothing has a
default. The two fields agents habitually omit — image `origin`, and the action
`layout`/`units` pair — are the two that fail silently. Write the full `tasks` inventory
and, where suites cap episodes, `max_steps`; `run_eval.py` reads both.
Validate before going on:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/skills/package-benchmark/scripts/validate_spec.py" \
    <repo>/.nautilus/benchmark-spec.json
```

It cross-checks shape against layout and color, slot widths against `dim`, units against
slots, and rejects `<UNKNOWN>`.

## 4 — Render the eval entry point

Copy `assets/run_eval.py.template` to `<repo>/scripts/run_eval.py` and fill the four slots
marked `REQUIRED`. The rest — declarations, chunk queue, logging, results file — reads the
spec at runtime; do not rewrite it. `--episodes` is per task; `--task-suite`/`--max-tasks`
select from the spec's `tasks` list. Flags and printed lines are the graded
interface: never rename, reword, or add a competing summary.
RL: render `assets/rl/run_eval.py.rl.template` instead.

Copy `assets/stub_policy_server.py` to `<repo>/tests/stub_policy_server.py` verbatim: it
builds a random policy from the spec, which makes the spec a tested claim.

## 5 — Add dependencies

Insert **at most two lines** above the `# {{EXTRA_PIP_INSTALLS}}` marker in
`<repo>/docker/Dockerfile`, then rebuild and bring the container up. Anything larger —
apt, base image, mounts — belongs to `dockerize-repo`; surface the need, do not edit.
IL needs `policy-websocket` (see Gotchas), RL `stable-baselines3[extra] hydra-core`.

## 6 — Smoke test

| Tier | Proves | Fatal? |
|---|---|---|
| L1 | `make → reset → 10 × step` inside the container | yes |
| L2 | `step` returns a finite numeric reward | RL yes, IL warn |
| L3 (IL) | stub server + `run_eval.py --episodes 1`, both exit 0 | yes |

Read `references/smoke-tests.md` before L3 and when a tier fails. L1 proves the import;
L3 proves the handshake, conversions, chunk accounting and success predicate — the tier
that matters.

## 7 — Receipts and registration

Write `<repo>/history.md` (what this run decided: classifier evidence, generated files,
smoke tails) and `<repo>/benchmark.md` (what the benchmark *is*: about, task inventory,
obs/action summary, how to run). Both English, at the repo root,
overwritten on re-run, never under `docker/`; sections in `references/receipts.md`.

To register, read `references/registry.md`. Publishing tags and pushes an image and
appends an `unverified` entry a maintainer later flips to verified. Submission never
edits the benchmark repo and never pushes to it.

## Gotchas

- **robosuite, LIBERO, RoboCasa and anything rendering through OpenGL emit bottom-up
  frames.** Declare `origin: lower`; wrong silently costs success rate.
- **The port is 8000**, the `policy-websocket` default; older material says 8765.
- **Install `policy-websocket` from git at a pinned 40-char SHA** — PyPI serves an
  incompatible protocol under the same name; numpy-downgrade caveat in
  `references/smoke-tests.md`.
- **Call `client.reset()` after every `env.reset()`**, or the previous episode's
  un-executed chunk bleeds silently into the next one.
- **Never wire against the repo's own websocket client** (openpi ships one);
  `policy-websocket` is mandatory on both ends.
- **No `--gui`, no `render()`, no `while True`** in anything a smoke tier runs.
- **Commit only `benchmark-spec.json` from `.nautilus/`**; the rest is session files.
- **Never `rm -rf` or re-clone the benchmark tree**, whatever a pin mismatch suggests.
- **Never invent, edit, filter or replay results.** Success predicates, task lists,
  trial counts, initial-state sampling and metric reporting are off limits. If a run
  cannot be made to pass, report the failure.

## Common rationalizations

| Rationalization | Reality |
|---|---|
| "The import works, so the benchmark works." | Import is L1's floor. Rendering, the handshake and the action mapping fail later. |
| "It is obviously RGB HWC uint8 top-down." | Required, no default. Undeclared axis order is how openpi's CHW/HWC split survived months of green runs. |
| "L3 wraps L1, and the server is fake anyway." | The stub is built from the spec. If L3 fails, the spec is a lie. |

## Verification

- [ ] `validate_spec.py` exits 0, and the second-task cross-check agreed.
- [ ] L1, L2, L3 each have a captured exit code and a recorded pass or fail.
- [ ] `<repo>/scripts/run_eval.py` contains no `{{` placeholder.
- [ ] `history.md` and `benchmark.md` are at the repo root, task inventory complete.

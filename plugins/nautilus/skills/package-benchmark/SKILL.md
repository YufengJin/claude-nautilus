---
name: package-benchmark
description: >-
  Gives a simulation benchmark repo an evaluation entry point and a machine-readable
  observation/action spec, plus, for an RL benchmark, a trainer whose checkpoints it
  evaluates; registers it only when asked. Use when dockerize-repo has classified a repo as
  a benchmark, IL or RL, when a benchmark has to be evaluated or trained on, or when asked
  to "wire up", "add eval to", "package" or "register" a simulator repo, even without the
  words "spec" or "benchmark". Not for building the image.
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
evaluated on or an RL agent trained on, or when a packaged benchmark must be registered.
Not for: a policy or training library with no environment (`serve-policy`, `train-policy`);
running an *already packaged* benchmark (`cross-eval`).

## 0 — Preflight

Recompute paths from `<repo>` at each step; no shell variable survives a command. Work the
steps in order, and write nothing in `<repo>` until both hold:

- `dockerize-repo` has finished with `<repo>`, as *Routing* in `nautilus-router` defines it.
- In the container, once `/tmp/entrypoint_done` exists, `import <pkg>` works. If it is down,
  start it from `<repo>/docker/docker-compose.headless.yaml`, always with `-p <slug>`.

If not, do as *Routing* in `nautilus-router` says; never regenerate `docker/` here. Only
services from that compose file are yours: never exec into, stop or remove a container this
session did not create; on a name collision pick another name.

Apply *The source pin* in `nautilus-router`; its outcome, or that there is no entry, goes in
`history.md`.

## 1 — Read the repo

Collect from the repo's own markdown: the task identifiers and how they are enumerated,
the control rate, the dataset or checkpoint pointer, any "how to evaluate" prose. Do not
re-probe CUDA, the package manager or the sim backend — `dockerize-repo` settled those.

## 2 — Classify IL or RL

One decision: does the environment define a reward the repo intends to train on? Read
`references/il-vs-rl.md` first: probes, threshold, and when to ask the user.

IL gets a policy-server eval client; RL gets a training script and checkpoint eval, and
IsaacGym is always RL and short-circuits most of this skill. On an RL verdict read
`references/rl-benchmarks.md`.

## 3 — Declare the spec

Introspect the environment **inside the container** on two different tasks, so the spec
describes the benchmark and not one scene. Write `<repo>/.nautilus/benchmark-spec.json`.

Read `references/spec-schema.md` first: how each field is answered, and the acceptance
checks that show the answers are true. Write the full `tasks` inventory and, where suites
cap episodes, `max_steps`; `run_eval.py` reads both. Then check that the spec is
consistent:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/skills/package-benchmark/scripts/validate_spec.py" \
    <repo>/.nautilus/benchmark-spec.json
```

## 4 — Render the eval entry point

Copy `assets/run_eval.py.template` (RL: `assets/rl/run_eval.py.rl.template`) to
`<repo>/scripts/run_eval.py` and fill the slots marked `REQUIRED`. The rest — declarations,
chunk queue, logging, results file — reads the spec at runtime; do not rewrite it. This
prints nothing for IL, and for RL only lines whose `{{…}}` you filled:

```bash
from='/nothing below here is benchmark-specific/,$p'
diff <(sed -n "$from" <template>) <(sed -n "$from" <repo>/scripts/run_eval.py)
```

Flags and printed lines are the graded interface: never rename, reword, or add a competing
summary.

IL: copy `assets/stub_policy_server.py` to `<repo>/tests/stub_policy_server.py` verbatim; it
builds a random policy from the spec.

## 5 — Add dependencies

Read *Dependencies* in `references/smoke-tests.md` first: the install line, and what to record
before editing and compare after. Insert **at most two lines** above the
`# <<<EXTENSION_INSERT_ABOVE>>>` marker in the file that the headless compose file's
`dockerfile:` names, then rebuild and bring the container up. Anything larger — apt, base
image, mounts — belongs to `dockerize-repo`; surface the need, do not edit. IL needs
`policy-websocket`, RL sb3 mode `stable-baselines3[extra] hydra-core tensorboardX wandb`.

## 6 — Smoke test

Run L1, L2, then L3 (IL) or L3_RL (RL). Read `references/smoke-tests.md` first: commands,
rules, what counts as a pass, and which failures are fatal. L3_RL is in
`references/rl-benchmarks.md`. On a failure follow the rule in `nautilus-router`, within
**two attempts per tier or acceptance check**. Stop conditions:

- A failure in the container's imports, rendering libraries or drivers is
  `dockerize-repo`'s. Report it; do not patch `docker/` here.
- A fatal tier failure ends packaging. After one, or with an acceptance check unmet, write
  the receipts, report, and do not register.

Record the tier or check, its command and exit code, the output as printed, and what was
tried; for L3 add the stub's log and `results.json`.

## 7 — Receipts and registration

Write `<repo>/history.md` (what this run decided) and `<repo>/benchmark.md` (what the
benchmark *is*), both in English, as `references/receipts.md` says.

Register only when asked; then read `references/registry.md`. Publishing tags and pushes an
image and appends an `unverified` entry a maintainer later flips to verified. Submission never
edits the benchmark repo and never pushes to it.

## Rules

- **`policy-websocket` is mandatory on both ends**, default port 8000. Never wire against
  the repo's own websocket client.
- **The environment decides every spec value.** Never change a spec value, a conversion or
  a check only to make a check pass.
- **Commit only `benchmark-spec.json` from `.nautilus/`**; the rest is session files.
- **Never `rm -rf` or re-clone the benchmark tree**, whatever a pin mismatch suggests.
- **Never invent, edit, filter or replay results.** Success predicates, task lists,
  trial counts, initial-state sampling and metric reporting are off limits. If a run
  cannot be made to pass, report the failure.

## Acceptance

Record each result in `history.md`. An RL benchmark skips what is marked IL. Record *not
applicable* only where a check allows it, with the evidence it asks for; it is never a pass.

- [ ] **Verdict:** every signal cites its evidence, as `references/il-vs-rl.md` requires.
- [ ] **Spec:** `validate_spec.py` exits 0. Its `cross-task check:` line is `recorded as done`
  and the two captures agree, or it is `not applicable` and *One task* in
  `references/spec-schema.md` holds. So does every check under *Acceptance* there.
- [ ] **Entry point:** `<repo>/scripts/run_eval.py` has no `{{` left and passes step 4's
  `diff`. In IL that holds two guarantees: every `env.reset()` is followed by
  `client.reset()` and an emptied chunk queue before the first action, and each request by
  exactly `min(recommended_execute_horizon, chunk length)` executed rows, unless the episode
  ends first. RL adds the checks in `references/rl-benchmarks.md`.
- [ ] **Observation (IL):** for every declared key, `extract()` returns the raw array
  (`np.array_equal`), changed only by length-1 axes the declared shape adds or drops.
- [ ] **Instruction (IL):** for each captured task, what `make_env` returned is exactly the
  instruction the benchmark gives after `reset_env`, and is empty only if
  `language.required` is false.
- [ ] **Success:** on an episode's last step, `is_success` equals the benchmark's own
  predicate (RL: `None` if it has none). IL calls it only then, so every episode the
  benchmark's protocol counts as a success ends, by itself or at the step cap, with the
  predicate true; cite the file and line.
- [ ] **Smoke:** every tier that applies has a captured exit code and a recorded pass or
  fail, and the tier rules and dependency checks in `references/smoke-tests.md` hold.
- [ ] **Receipts:** both are at the repo root, with a complete task inventory.

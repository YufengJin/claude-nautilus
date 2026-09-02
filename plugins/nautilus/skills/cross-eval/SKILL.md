---
name: cross-eval
description: >-
  Runs a robot-learning policy against a simulation benchmark end to end over the
  policy-websocket protocol and reports the measured success rate. Use whenever a policy and
  a benchmark in different repos or containers must be made to talk and be scored — "run
  openpi on LIBERO", "evaluate this checkpoint on that suite", "cross-eval A against B" — or
  whenever a request asks for a benchmark number from a checkpoint, even if it names no
  server, socket or container.
---

# Cross-eval a policy against a benchmark

This is the only nautilus skill that reports a measured result, so the rule against
inventing one comes first.

## Never fabricate a result

Never invent, edit, filter, reorder or replay benchmark output. Never modify a success
predicate, a task definition, trial accounting, initial-state sampling or metric
reporting — not in the benchmark repo, not in the client, not in the log. Never loosen
the requested sizing (trials, tasks, step caps) to make a run finish.

Every number you report must already be a substring of a line the benchmark itself
printed. `scripts/collect_result.py` enforces it: the number comes out of the run log
and there is no flag for passing one in.

A run that cannot be made to pass is reported as a failure with its stage and evidence.
A failure reported honestly is a result. An invented pass is not.

## Delegate both sides — always

Two trees are involved: a **policy repo** (checkpoint and inference code) and a
**benchmark repo** (environment and task suite), located per *Finding the two trees*.
Before building or running anything yourself:

1. **Invoke the `package-benchmark` skill on the benchmark tree.** Give it the tree path
   and require that the client speak `policy-websocket`.
2. **Invoke the `serve-policy` skill on the policy tree.** Give it the tree path, the
   benchmark name and the benchmark spec path from step 1.

Each reports back its side's spec path and entry point. Delegate each to a subagent where
the host offers one, keeping its exploration out of this context. Keep that order — the
policy side may read the benchmark's spec. Both assume their tree already has a working
container image; when one does not, invoke `dockerize-repo` on that tree first.

**The one fast path.** Skip a side only when its artefacts are on disk, checked this
session and never recalled from earlier work: the benchmark needs a
`.nautilus/benchmark-spec.json` that parses plus the `scripts/run_eval.py` it describes;
the policy needs `scripts/policy_server.py` and `.nautilus/serving.md`. Anything missing
or unparseable means the side is not prepared — delegate.

## Standing rules

- **Ignore the repo's own transport library.** openpi ships
  `openpi_client.websocket_client_policy` and other repos ship equivalents; do not read
  or import them to judge compatibility. `policy-websocket` is mandatory on both ends.
- **Hands off containers you did not create.** Never assume a same-named container is
  reusable; never exec into, stop or remove one you did not start. On a collision take
  another name — `scripts/pick_endpoint.py --name <base>` supplies one and a free port.
- **Never clone.** Both trees are inputs. If a source pin needs checking and the tree has
  no `.git`, skip the check and say so in the summary. Never `rm -rf` a repo.
- **Write nothing into the benchmark tree.** Logs, result file, summary and any compose
  override belong in the run directory or the policy tree.

## Finding the two trees

Derive both from the workspace; do not wait for an argument.

1. Any path the request names.
2. The well-known container mounts: `/app` is the policy tree, `/app_bench` the
   benchmark tree, when they exist.
3. Otherwise the working directory and its immediate subdirectories: a repo holding
   `checkpoints/` or `scripts/policy_server.py` is the policy side; one holding
   `.nautilus/benchmark-spec.json`, `bddl/` or `tasks/` + `envs/` is the benchmark side.

Two candidates: take the one whose markers are complete, naming both. None: stop, report which
lookups you ran and what each returned, and what a caller must supply. Never clone.

## Running it

**Run directory:** `/app` when it exists and is writable, making the graded log exactly
`/app/run.final.log`; otherwise
`<policy>/.nautilus/cross-eval/<benchmark>-<UTC yyyymmddTHHMMSSZ>/`. Recompute it in every
step — nothing survives between commands.

1. **Pick the endpoint** with `scripts/pick_endpoint.py`, adding `--port <n>` when the
   port is fixed for you. A requested busy port fails there rather than moving silently.
2. **Start the server** as `serve-policy` reported, on that port, teeing its output to
   `<run dir>/run.<timestamp>.log`. Fresh timestamp per attempt; never reuse a path.
3. **Prove the two sides can talk before spending a rollout:**
   `policy-websocket-probe --addr 127.0.0.1:<port> --json` (or
   `python3 -m policy_websocket.probe …`). Exit 0 means a contract was negotiated — save
   the JSON to `<run dir>/contract.json`. On non-zero read
   `references/handshake-failures.md`: a client run against a server that failed to
   negotiate fails every episode identically and the log never says why. Let the probe
   exit first — it holds a session, and a single-session server would answer the client
   `NOT_READY`.
4. **Run the client** at the sizing you were given, appending to the same log.
5. **Collect.** Copy that attempt's log to `<run dir>/run.final.log`, run
   `collect_result.py` as below, and print the line it emits.

Leave both sides running, so the summary can be reproduced.

## The result file

```
python3 "${CLAUDE_PLUGIN_ROOT}/skills/cross-eval/scripts/collect_result.py" --run-log <run dir>/run.final.log \
  --out <run dir>/cross-eval-result.json --contract-json <run dir>/contract.json \
  --policy <name> --benchmark <name> --port <n> \
  --server-cmd '<verbatim>' --client-cmd '<verbatim>'
```

`--help` lists the remaining metadata flags; pass every one you know. It writes schema
`nautilus.cross-eval.result/1` — read `references/result-schema.md` before consuming or
extending it. `evidence.success_rate_line` carries the verbatim log line the rate came
from, which is what makes the file auditable. Exit 3 means a pass the log does not
support was claimed; report the failure instead.

**On failure, still write it**, with `--status failed --failure-stage <stage>
--failure-reason <text>`. A failed cross-eval with a result file is diagnosable.

**Then the human summary.** Fill `assets/cross-eval-summary.md.template` into
`<run dir>/cross-eval-summary.md` and print its path. Absolute paths in full, never `~`
or `…` — the commands in it get pasted and run.

## When it fails

Read `references/handshake-failures.md` only when the probe exits non-zero or every
episode fails identically; `references/run-loop.md` only when a containerised side will
not come up, or the benchmark tree gains files.

Three failures give no signal you would recognise later:

- **A finite loss and a moving arm are not correctness.** A transposed image, a
  bottom-up frame or an inverted gripper sign each yield a clean run with a quietly worse
  score. If the rate is surprisingly low, compare the contract's `layout`, `origin`,
  `color` and `action_spec` against what the environment actually renders first.
- **A missing `reset` between episodes is silent** — the server replays the previous
  chunk's tail into the new episode and nothing errors.
- **`success_rate: 0.0` with every episode completing is a wiring failure, not a weak
  policy.** Diagnose it; never report it as a score.

A low rate has two unrelated causes and one probe separates them: ask the *served*
checkpoint for actions on frames it was **trained on** and compare against the recorded
actions. Reproduced → serving is faithful and the cause is upstream (the data, the horizon,
the training itself); not reproduced → the adapter is wrong and no score from it means
anything. Run that before reporting any surprisingly low number.

## Before calling it done

- [ ] Both side skills ran, or the fast path was satisfied by files checked this session
- [ ] `<run dir>/run.final.log` is non-empty and is a copy of one real attempt, and the
      result file's `evidence.success_rate_line` quotes a line in it
- [ ] The probe negotiated a contract and `contract.json` holds it
- [ ] Every path in the summary is absolute and unabbreviated
- [ ] `git -C <bench> status --porcelain --untracked-files=all` is unchanged, or the tree
      has no `.git` and the summary says so

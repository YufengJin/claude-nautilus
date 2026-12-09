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

## Never fabricate a result

Never invent, edit, filter, reorder or replay benchmark output. Never modify a success
predicate, a task definition, trial accounting, initial-state sampling or metric
reporting — not in the benchmark repo, not in the client, not in the log. Never loosen
the requested sizing (trials, tasks, step caps) to make a run finish or fit the hardware.

Every number you report must already be a substring of a line the benchmark itself
printed. `scripts/collect_result.py` enforces it.

A failure reported with its stage and evidence is a result; an invented pass is not.

## Delegate both sides — always

Before building or running anything yourself:

1. **Invoke the `package-benchmark` skill on the benchmark tree.** Give it the tree path;
   its client must speak `policy-websocket`.
2. **Invoke the `serve-policy` skill on the policy tree.** Give it the tree path only:
   the server is benchmark-agnostic.

Each reports its side's spec path and entry point. Delegate them per `nautilus-router`'s
*Delegation*. A tree `dockerize-repo` has not finished with needs that first.

**The one fast path.** Skip a side only when its artefacts are on disk, checked this
session: the benchmark needs a `.nautilus/benchmark-spec.json` that parses plus a
`scripts/run_eval.py` passing `package-benchmark`'s step-4 drift check; the policy needs a `.nautilus/serving.md` with no
failed criterion whose recorded SHA-256 equals the current `scripts/policy_server.py`'s.
Otherwise delegate.

## Standing rules

- **Ignore the repo's own transport library** (e.g. `openpi_client`):
  `policy-websocket` is mandatory on both ends.
- **Training fixes the served contract, and the served file is `serve-policy`'s.**
  Never widen its spec or rename its inputs to fit what a client sends; a change to it
  is a re-run of `serve-policy` to its acceptance. Never remove the server's token.
- **Hands off containers you did not create.** Never reuse, exec into, stop or remove
  one. On a collision take the name `scripts/pick_endpoint.py --name <base>` returns.
- **Never clone, never `rm -rf` a repo.** Apply `nautilus-router`'s *The source pin*; the
  summary gives its outcome.
- **Write nothing into the benchmark tree;** outputs go in the run directory or the
  policy tree.

## Finding the two trees

Derive both from the workspace, never waiting for an argument, as `references/run-loop.md`
*Finding the two trees* says.

## Running it

**Run directory:** `/app` when it exists and is writable, otherwise
`<policy>/.nautilus/cross-eval/<benchmark>-<UTC yyyymmddTHHMMSSZ>/`. Choose it once;
write its absolute path in every command. Read `references/run-loop.md` before
starting a side.

1. **Pick the endpoint** with `scripts/pick_endpoint.py`, adding `--port <n>` when the
   port is fixed for you.
2. **Start the server** as `serve-policy` reported, on that port, with
   `--save-model-inputs <run dir>/model-inputs` relative to the policy tree, appending
   its output to `<run dir>/run.<timestamp>.log`. Never reuse a path across attempts.
3. **Probe before spending a rollout:** `policy-websocket-probe --addr 127.0.0.1:<port>
   --json` with the client's own declarations:
   `--camera NAME:HxWxC:DTYPE:LAYOUT:COLOR:ORIGIN` and `--state NAME:DIM` per input,
   `--action-dim <the environment's>`, and `--task`/`--token` where needed. Only exit 0
   lets the client start; save that JSON to `<run dir>/contract.json`. Otherwise the
   stage is `handshake` and the output its evidence. The probe holds a session: let it
   exit before the client starts.
4. **Run the client** at the sizing you were given. Append its output to that log and to
   its own `<run dir>/client.<timestamp>.log`; pass `--log-dir <run dir>`, that very
   path wherever the client runs.
5. **Collect.** Copy the attempt's logs to `<run dir>/run.final.log` and `client.final.log`,
   run the command below and print its line. Leave both sides running.
6. **Check the wiring trace** (Timing names it): `scripts/check_trace.py <trace>` reports a
   task and seed under `fresh`; run the client once more at them, `--episodes 1 --log-dir
   <run dir>/fresh`, then save `check_trace.py <trace> --fresh <its trace>` to
   `<run dir>/trace-check.json`.

## The result file

```
python3 "${CLAUDE_PLUGIN_ROOT}/skills/cross-eval/scripts/collect_result.py" --run-log <run dir>/client.final.log \
  --out <run dir>/cross-eval-result.json --contract-json <run dir>/contract.json \
  --policy <name> --benchmark <name> --port <n> \
  --server-cmd '<verbatim>' --client-cmd '<verbatim>'
```

If the client printed nothing, pass `run.final.log` and `--no-client-output`. Add every
other flag you know. Read `references/result-schema.md` before using the file.

**When a check fails**, follow `nautilus-router`'s failure rule. A failed run still
gets this file, from that attempt's output, with `--status failed --failure-stage <stage>
--failure-reason <text> --failure-evidence <lines or paths>`.

**Then the human summary.** Fill `assets/cross-eval-summary.md.template` into
`<run dir>/cross-eval-summary.md` and print its path.

## Wiring acceptance

A clean probe and a finished run prove none of these. Before reporting a rate, check each
that applies, on the code that produced it, with evidence in the run directory.
"Received" means at the model's input. If one fails, the run failed at `rollout`; if one
needs training data you cannot obtain, it is unverified, never met.

1. **Declarations:** each camera's shape, dtype, layout, colour and origin, and each
   state's ordered slots, match an array captured from the environment, not the contract.
2. **Images:** per policy camera, a received frame has the view, orientation (both axes),
   axis order and colours of its training frames. Compare the two images. The environment
   renders at their resolution, or the caveats give both.
3. **State:** each received slot has the quantity, order, unit and rotation format of
   training. Compare it with the simulator's named values and a training record.
4. **Actions:** `action_spec`'s space, slot order, units, scale and `dt` match the running
   environment's controller and control period. The action served for a training step
   that opens the gripper opens the simulated one via the client's action path; likewise
   closing. Read its joints.
5. **Timing:** `horizon` comes from the response, not the array shape. The trace that
   counts is the `trace.jsonl` beside the `results.json` `client.final.log` names, and
   `trace-check.json`, from it, has `timing` met: each executed action is where the
   `merge` rule puts row `k` of a chunk asked for at step `t`, step `t+k`.
6. **Episodes:** its `episodes` is met: every episode opens `env_reset`, `reset`,
   `request`, its first chunk owes nothing to an earlier episode, and a fresh session's
   first chunk equals the trace's at the same task and seed.
7. **Session:** its `session` is met: one session per episode, no event after an `error`.
8. **Language:** when `obs_spec.language.required`, each episode's received instruction
   is non-empty and is the benchmark's for that task. If it has no such field, the
   client derives one from the task identity; the summary quotes it next to the score.

Never report as a score:

- **`success_rate: 0.0` with every episode completing.** Record it as failed at `rollout`.
- **A surprisingly low rate** until the *served* checkpoint, given frames it was
  **trained on**, reproduces the recorded actions. If it does not, no score from it counts.

## Before calling it done

- [ ] Both side skills ran, or the fast path was satisfied by files checked this session
- [ ] `run.final.log` and, if the client printed, `client.final.log` are from one real
      attempt; any `evidence.success_rate_line` is in both
- [ ] The probe exited 0 and `contract.json` holds its output
- [ ] `<run dir>/model-inputs/` holds the client's calls
- [ ] The summary gives each wiring criterion's outcome and evidence path
- [ ] Every path in the summary is absolute and unabbreviated
- [ ] The benchmark tree matches its baseline, or has no `.git` and the summary says so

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
session: the benchmark needs a `.nautilus/benchmark-spec.json` that parses plus the
`scripts/run_eval.py` it describes; the policy needs a `.nautilus/serving.md` with no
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

Derive both from the workspace; do not wait for an argument.

1. Any path the request names.
2. The container mounts, when they exist: `/app` is the policy tree, `/app_bench` the
   benchmark tree.
3. Otherwise the working directory and its immediate subdirectories: a repo holding
   `checkpoints/` or `scripts/policy_server.py` is the policy side; one holding
   `.nautilus/benchmark-spec.json`, `bddl/` or `tasks/` + `envs/` is the benchmark side.

Two candidates: take the one whose markers are complete, naming both. None: stop and
report each lookup, its result and what a caller must supply.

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
   its own `<run dir>/client.<timestamp>.log`; pass `run_eval.py --log-dir <run dir>`.
5. **Collect.** Copy the attempt's logs to `<run dir>/run.final.log` and `client.final.log`,
   run the command below and print its line. Leave both sides running.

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
5. **Timing:** `horizon` comes from the response, not the array shape. In a request and
   execution trace, `actions[b][k]` is used only for step `t+k`, `t` being the step of
   the observation sent.
6. **Episodes:** that trace has one `reset` between each environment reset and the first
   `get_action`, and uses no earlier episode's chunk. At a fixed seed, the first chunk
   equals a fresh session's for the same observation.
7. **Session:** an error frame leaves the session valid; the trace has no reconnect
   within an episode.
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

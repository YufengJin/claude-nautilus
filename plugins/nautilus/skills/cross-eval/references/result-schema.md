# `nautilus.cross-eval.result/1`

The machine-readable half of a cross-eval's output, written by
`scripts/collect_result.py` to `<run dir>/cross-eval-result.json`. The human half is
`<run dir>/cross-eval-summary.md`. The graded artefact is still `run.final.log`;
this file is a cross-check against it, and a disagreement between the two is itself a
finding.

Every key below is always present. A consumer must tolerate `null` in every nullable
position rather than assuming a field it needs was populated.

## Fields

| Key | Type | Meaning |
|---|---|---|
| `schema` | str | Always `"nautilus.cross-eval.result/1"`. Version the string, never the shape. |
| `status` | str | `passed`, `failed` or `blocked`. See below. |
| `policy.name` | str \| null | Policy identifier, e.g. `openpi`. |
| `policy.repo` | str \| null | Absolute path of the policy tree. |
| `benchmark.name` | str \| null | Benchmark identifier, e.g. `libero`. |
| `benchmark.repo` | str \| null | Absolute path of the benchmark tree. |
| `benchmark.suite` | str \| null | Task suite the client was pointed at, e.g. `libero_object`. |
| `endpoint.host` | str \| null | Address the server bound. |
| `endpoint.port` | int \| null | Port the server bound. |
| `server_cmd` | str \| null | Verbatim command that started the policy server. |
| `client_cmd` | str \| null | Verbatim command that ran the rollouts. |
| `contract` | object \| null | `policy-websocket-probe --json` output, verbatim. Proof the two sides negotiated, and the record of what they negotiated. |
| `success_rate` | float \| null | Fraction in `0..1`. `null` when the log states no rate that can be read. |
| `total_episodes` | int \| null | Episodes the run was supposed to cover. `null` when the log states no count that can be read. |
| `successes` | int \| null | Successful episodes: counted from `episodes` when parsed, otherwise `round(success_rate * total_episodes)`. |
| `episodes` | list | Per-episode records, `[]` when the log's format was not recognised. |
| `episodes[].index` | int | Episode index as the client printed it. |
| `episodes[].success` | bool | |
| `episodes[].return` | float | Present only when the log printed a return. |
| `wall_seconds` | float \| null | Wall time of the graded attempt. |
| `evidence.run_log` | str | Absolute path of the log every number was read from: the client's own output. With `--no-client-output` it is the shared log, and no number is read. |
| `evidence.success_rate_line` | str \| null | The verbatim log line the rate came from. |
| `evidence.success_rate_pattern` | str \| null | `total_or_overall` or `success_rate` — which label matched. |
| `evidence.total_episodes_line` | str \| null | The verbatim log line the episode count came from. |
| `failure` | object \| null | `null` on success; otherwise `{stage, reason, evidence}`. |
| `failure.stage` | str | One of `locate`, `prepare`, `server_start`, `handshake`, `rollout`, `collect`. `collect` when the caller named none, recorded in `notes`. |
| `notes` | list of str | Machine-generated caveats — a refused line, occurrences that state different values, an episode count that disagrees with the parsed episodes, an unreadable contract file, an unnamed failure stage. Never empty for a run that had one. |
| `generated_at` | str | UTC, `%Y-%m-%dT%H:%M:%SZ`. |

## `contract`

The probe's report. It is proof only when `ok` is true and its own `contract` is non-null.

| Key | Meaning |
|---|---|
| `ok` | `reachable` is true and `problems` is empty; the same verdict as exit 0. |
| `reachable` | The WebSocket upgrade succeeded and the server's prelude was read. |
| `dialect` | `v1`, `legacy`, or `null` when no prelude was read. `legacy` has no contract. |
| `protocol`, `metadata` | The prelude's protocol block (`null` for a legacy peer) and its flat metadata. |
| `contract` | What `hello` negotiated; `null` unless it succeeded. |
| `connect_ms`, `ping_ms` | Time to a completed handshake, and the ping round trip. |
| `reset_ok` | `reset` was accepted. |
| `action` | Shape, range, horizon and `dt` of the chunk returned for one zero observation. |
| `problems` | One line per failed check. |

## `status`

- `passed` — the run completed and the log carries a success rate. It says nothing about
  whether the rate is *good*; that judgement belongs to whoever set the threshold.
- `failed` — the run reached the benchmark but did not produce a usable rate, or the
  caller found a defect worth failing on. `failure` is populated.
- `blocked` — the run never got far enough to measure anything: a side could not be
  located or prepared, the server never came up, the handshake never negotiated.

## Exit codes

- `0` — the result file was written.
- `2` — the arguments are invalid, such as a pass with a failure reason, or the run log
  is missing, empty or unreadable; nothing is written. If neither side printed
  anything, report its stage and evidence without a result file. Never write a log by hand.
- `3` — `--status passed` was given and the log has no readable success-rate line;
  nothing is written. Report the failure instead.

## How the numbers are extracted

The labels, values and their order are `RATE_LABELS`, `RATE_VALUE`, `EPISODE_COUNT_LABELS`,
`EPISODE_COUNT_VALUE` and `EPISODE_PATTERNS` in `scripts/collect_result.py`. The first label
found decides. If one occurrence of it cannot be read unambiguously, or two, on one line
or several, state different values, the number is `null`, `notes` quotes them, and no
other label replaces it. A label naming another metric, such as a target or a running rate, does not
count. A restatement such as `0.76 (76.0%)` may differ only by the rounding of the
printed values. A rate above `1.0` needs a `%` or such a restatement, as in
`33.3 (1/3)`; a whole number needs one exactly equal, as in `40 (4/10)`. No number is read with `--no-client-output`, with status `blocked`, or with a
failure stage before `rollout`.

An unrecognised episode format is not an error: `episodes` stays `[]`, `success_rate` and
`total_episodes` still come from the summary lines, and `successes` is derived. Never
hand-write episode records.

## Consuming it

Read `evidence.run_log`, find `evidence.success_rate_line` in it, and confirm
`success_rate` is that line's number. That check is cheap, and it is the whole reason the
evidence fields exist: a result file that cannot be traced back to a log line should be
treated as absent, not as a result.

`contract` being `null` means the run was never proven to have two ends talking to each
other. Treat such a result as unverified regardless of its `success_rate`.

## Extending it

Add keys; never repurpose one. Consumers ignore unknown keys, so a new field is
backward-compatible and a changed meaning is not. Renaming or retyping anything above
means `schema` becomes `nautilus.cross-eval.result/2`.

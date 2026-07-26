# `nautilus.cross-eval.result/1`

The machine-readable half of a cross-eval's output, written by
`scripts/collect_result.py` to `<run dir>/cross-eval-result.json`. The human half is
`<run dir>/cross-eval-summary.md`. The graded artefact is still the run log; this file
is a cross-check against it, and a disagreement between the two is itself a finding.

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
| `success_rate` | float \| null | Fraction in `0..1`. `null` when the log carried no rate. |
| `total_episodes` | int \| null | Episodes the run was supposed to cover. |
| `successes` | int \| null | Successful episodes: counted from `episodes` when parsed, otherwise `round(success_rate * total_episodes)`. |
| `episodes` | list | Per-episode records, `[]` when the log's format was not recognised. |
| `episodes[].index` | int | Episode index as the client printed it. |
| `episodes[].success` | bool | |
| `episodes[].return` | float | Present only when the log printed a return. |
| `wall_seconds` | float \| null | Wall time of the graded attempt. |
| `evidence.run_log` | str | Absolute path of the log every number was read from. |
| `evidence.success_rate_line` | str \| null | The verbatim log line the rate came from. |
| `evidence.success_rate_pattern` | str \| null | `total_or_overall` or `success_rate` — which pattern matched. |
| `evidence.total_episodes_line` | str \| null | The verbatim log line the episode count came from. |
| `failure` | object \| null | `null` on success; otherwise `{stage, reason, evidence}`. |
| `failure.stage` | str | One of `locate`, `prepare`, `server_start`, `handshake`, `rollout`, `collect`. |
| `notes` | list of str | Machine-generated caveats — a percent-less rate above 1.0, an episode count that disagrees with the parsed episodes, an unreadable contract file. Never empty for a run that had one. |
| `generated_at` | str | UTC, `%Y-%m-%dT%H:%M:%SZ`. |

## `status`

- `passed` — the run completed and the log carries a success rate. It says nothing about
  whether the rate is *good*; that judgement belongs to whoever set the threshold.
- `failed` — the run reached the benchmark but did not produce a usable rate, or the
  caller found a defect worth failing on. `failure` is populated.
- `blocked` — the run never got far enough to measure anything: a side could not be
  located or prepared, the server never came up, the handshake never negotiated.

`passed` cannot be claimed without evidence. `collect_result.py` exits 3 when
`--status passed` is passed and the log has no success-rate line, and writes nothing.

## How the numbers are extracted

Rate patterns, tried in this order, first match in the file wins — deliberately the same
`re.search` semantics the harness grader uses on the same log, so the two cannot disagree
about which line they read:

1. `(?:Total|Overall)\s+success\s+rate\s*[:=]\s*([0-9]*\.?[0-9]+)\s*(%?)`
2. `success[_ ]rate\s*[:=]\s*([0-9]*\.?[0-9]+)\s*(%?)`

Normalisation: divide by 100 when a `%` immediately follows the number. A value above
`1.0` with no percent sign is also divided by 100, and that fact is recorded in `notes`.

Episode-count patterns: `Total\s+episodes\s*[:=]\s*(\d+)`, then `\bepisodes\s*[:=]\s*(\d+)`,
then the number of per-episode lines parsed.

Per-episode patterns, first one that matches at least one line wins:

1. `ep <i>/<n>: return=<f> success=<True|False>` — the client `package-benchmark` renders.
2. `episode <i> … success[:=]<True|False|1|0>` — case-insensitive, for third-party clients.

An unrecognised episode format is not an error: `episodes` stays `[]`, `success_rate` and
`total_episodes` still come from the summary lines, and `successes` is derived. Do not
"fix" this by hand-writing episode records.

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

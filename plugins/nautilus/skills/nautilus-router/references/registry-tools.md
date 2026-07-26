# The nautilus registry, in full

The registry is a small, curated, **read-only** MCP server (`plugins/nautilus/mcp/nautilus/`)
listing benchmark and policy container images that a maintainer has built and verified. It is
a convenience, never a gate: a repo that is absent from it is a repo nobody has registered
yet, not a repo nautilus cannot handle.

## The three tools

| Tool | Arguments | Returns |
|---|---|---|
| `list_benchmarks` | `status` (default `"verified"`, `null` for all), `category` | `{count, benchmarks, formatted_table}` |
| `lookup_benchmark` | `name_or_url` | `{found: true, benchmark, match_type}` or `{found: false, reason}` |
| `get_benchmark_spec` | `name` | `{found: true, spec}` or `{found: false, reason}` |

**There is no policy registry**, and no `list_policies` / `lookup_policy` /
`get_policy_spec`. There used to be, over a data file that held the literal text
`policies: []` for its entire life, so the three could only ever answer "not found". A policy's
compatibility with a benchmark is now decided per connection by the policy-websocket
handshake, which is a better answer than a stored list could be. Do not go looking for them.

`formatted_table` is a pre-rendered fixed-width table, and the literal string `(empty)` when
there are no rows. Prefer it when showing a listing to a person; read the structured list when
you need a field.

`category` matching is case-insensitive; the values in use are `il`, `rl` and `mixed`.

## How `lookup_*` matches

`name_or_url` accepts a bare name (`libero`), a GitHub URL, or an SSH remote. Matching tries
four strategies in order and takes the first hit, reporting which one fired in `match_type`:

1. `exact_name`
2. `exact_url`
3. `fuzzy_basename` — last path segment of the URL, `.git` stripped. So
   `git@github.com:someone/RoboTwin.git` finds `robotwin`.
4. `fuzzy_normalized` — lowercased, trailing digits removed, non-alphanumerics removed. So
   `ManiSkill3` and `mani-skill` both find `maniskill`.

This is deliberately fork-tolerant: the registry pins images built from *forks* of the
upstream benchmarks, so a user pointing at their own fork still resolves. Report the
`match_type` when it is fuzzy — a fuzzy hit on someone else's fork is worth a sentence.

## Reading the answers

- **Every negative carries a `reason`. Read it before deciding what it means.** A benchmark
  that is registered but ships no spec answers `{found: false, registered: true, reason: …}`,
  and the reason says why — usually that it is a reinforcement-learning training environment
  with no single-environment interface to describe, or that an old capture was too incomplete
  to publish. That is a fact to act on, not a gap to work around: measure the observation and
  action layout from the environment yourself.
- **An unregistered benchmark is not an unsupported one.** `list_benchmarks` shows verified
  entries by default. Pass `status=null` to see the ones with a source pin and a spec but no
  published image yet — that is still most of what packaging one needs.
- **`match_type` is worth reporting when it is fuzzy.** A fuzzy hit on somebody else's fork
  deserves a sentence before you pull the image it names.
- **The spec's `provenance` block says how much of it was measured.** `method: captured` with
  `cross_task_verified: true` is a spec read off a live environment and checked against a
  second task. Anything else, and `provenance.derived` lists field by field what was reasoned
  to and by what rule. Check those fields first when a policy binds cleanly but behaves oddly.

## Writing to the registry

There is no write tool, on purpose. Submission and verification go through
`plugins/nautilus/lib/registry/registry_submit.py` and `registry_verify.py`, which edit the
YAML so the change shows up as a reviewable git diff, then
`plugins/nautilus/lib/ci/validate_registry.py` checks that every claim in it is backed. Never
edit `plugins/nautilus/mcp/nautilus/data/benchmarks.yaml` by hand and never read it instead of
calling a tool — the tool boundary is what keeps "what the registry says" a single answer.

An entry submitted without a spec must give a `--spec-absent-reason`, and the reason is what
`get_benchmark_spec` returns to the next reader. Write it for them.

## Tool names differ per host

The base names above are stable; the prefix is not. Claude Code namespaces a plugin's MCP
tools as `mcp__plugin_<plugin>_<server>__<tool>`, which makes the listing tool
`mcp__plugin_nautilus_nautilus__list_benchmarks`. Other hosts use their own scheme or none.
Match on the trailing base name rather than the full string, and if no tool ending in
`list_benchmarks` is available, the server is simply not connected here — see
`references/host-capabilities.md`.

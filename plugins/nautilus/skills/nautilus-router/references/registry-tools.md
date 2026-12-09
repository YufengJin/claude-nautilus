# The nautilus registry, in full

The registry is a small, curated, **read-only** MCP server (`plugins/nautilus/mcp/nautilus/`)
of simulation benchmarks: a source pin for each, plus a verified image and an
observation/action spec where they exist. It is a convenience, never a gate.

## The three tools

| Tool | Arguments | Returns |
|---|---|---|
| `list_benchmarks` | `status` (default `"verified"`, `null` for all), `category` | `{count, benchmarks, formatted_table}` |
| `lookup_benchmark` | `name_or_url` | `{found: true, benchmark, match_type}`, plus `image_hint` when `image_pullable` is false; or `{found: false, reason}` |
| `get_benchmark_spec` | `name` | `{found: true, spec, formatted_spec}` or `{found: false, reason}`, the latter with `registered: true` when the entry exists |

These are the only tools. A policy's compatibility with a benchmark is decided per connection
by the policy-websocket handshake, not by a stored list.

`formatted_table` is a pre-rendered fixed-width table, and the literal string `(empty)` when
there are no rows. Prefer it when showing a listing to a person; read `benchmarks`, which holds
the same fields per entry, when you need one. Every other field — notes, branch, digest, `build` —
comes from `lookup_benchmark` with the entry's name.

`category` matching is case-insensitive; the values in use are `il`, `rl` and `mixed`.

## How `lookup_benchmark` matches

`name_or_url` accepts a bare name (`libero`), a GitHub URL, or an SSH remote. Matching tries
four strategies in order and takes the first hit, reporting which one fired in `match_type`:

1. `exact_name`
2. `exact_url`
3. `fuzzy_basename` — last path segment of the URL, `.git` stripped. So
   `git@github.com:someone/RoboTwin.git` finds `robotwin`.
4. `fuzzy_normalized` — lowercased, trailing digits removed, non-alphanumerics removed. So
   `ManiSkill3` and `mani-skill` both find `maniskill`.

This is deliberately fork-tolerant: the registry pins images built from *forks* of the
upstream benchmarks, so a user pointing at their own fork still resolves.

## Reading the answers

- **`{found: false, registered: true, reason}`** from `get_benchmark_spec`: the benchmark is
  registered and has no readable spec. Act on the `reason`, and measure any observation or
  action layout you need from the environment itself.
- **`list_benchmarks` shows verified entries by default**: their image passed the smoke tests.
  Whether an image can be pulled is `image_pullable`, blank if never checked.
  `status=null` adds the unverified ones: a source pin, a spec or the stated reason there is
  none, and no verified image.
- **The spec's `provenance` block says how much of it was measured.** `method` is `captured`
  (read off a live environment), `migrated` (carried over from an earlier capture) or
  `declared` (read from source). `cross_task_verified` says whether a second task was built
  and stepped. When `captured_from.verify_env_id` is null, the benchmark has one task and that
  check is not applicable. Whatever the method, `derived` lists each required field that was
  not read off the environment, with the rule that produced it; an empty list claims nothing was inferred.

## Writing to the registry

There is no write tool, on purpose: submission goes through the `package-benchmark` skill
(`skills/package-benchmark/references/registry.md`) and produces a reviewable git diff.
Never edit the registry YAML by hand and never read it instead of calling a tool — the tool
boundary is what keeps "what the registry says" a single answer.

## Tool names differ per host

The base names above are stable; the prefix is not. Claude Code namespaces a plugin's MCP
tools as `mcp__plugin_<plugin>_<server>__<tool>`, which makes the listing tool
`mcp__plugin_nautilus_nautilus__list_benchmarks`. Other hosts use their own scheme or none.
Match on the trailing base name rather than the full string. If no tool ending in
`list_benchmarks` is available, the server is not connected here.

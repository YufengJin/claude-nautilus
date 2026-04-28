---
name: benchmark
description: Show verified benchmark images. Use when user types /benchmark or asks "what benchmarks are available", "show verified benchmarks", "list benchmarks". Calls MCP tool list_benchmarks and prints the returned table verbatim.
---

# /benchmark — Verified Benchmark Registry

Display the curated list of benchmarks with verified docker images and source repos.

## Action

1. Call `mcp__nautilus__list_benchmarks` (no args; defaults to `status=verified`).
2. Print the returned `formatted_table` field verbatim. Do not paraphrase.

For a single benchmark by name: call `mcp__nautilus__lookup_benchmark` with `{name}`.
For benchmark obs/action layout: call `mcp__nautilus__get_benchmark_spec` with `{name}`.

## How to add a new entry (maintainer-only)

Adding to `/benchmark` is a manual git workflow — no agent can do it for you. The MCP server is read-only at runtime.

Steps for a plugin maintainer:
1. Run `env-generator` (then `benchmark-env-generator`) on the benchmark repo. The agent produces a local artifact at `<repo>/.nautilus/benchmark-spec.json` (IL only) and builds the docker image.
2. Copy that JSON into this plugin repo: `mcp/nautilus/specs/benchmarks/<name>.json`.
3. Append a row to `mcp/nautilus/data/benchmarks.yaml` (`name`, `image`, `image_id`, `size`, `github`, `category`, `status: verified`, `verified_at`, `notes`).
4. `git commit` and cut a new plugin release.

End-users running the agent on their own repos will see the local docker image build successfully; they will NOT see their entry under `/benchmark` until a maintainer ships the curated update above.

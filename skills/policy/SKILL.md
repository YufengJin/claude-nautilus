---
name: policy
description: Show verified policy server images. Use when user types /policy or asks "what policies are available", "show registered policies", "list policies". Calls MCP tool list_policies and prints the returned table verbatim.
---

# /policy — Verified Policy Registry

Display the curated list of policies whose `policy_server.py` has been rendered, smoke-tested, and pushed.

## Action

1. Call `mcp__nautilus__list_policies` (no args; defaults to `status=verified`).
2. Print the returned `formatted_table` field verbatim. Do not paraphrase.

For a single policy by name or github url: call `mcp__nautilus__lookup_policy` with `{name_or_url}`.
For policy spec details: call `mcp__nautilus__get_policy_spec` with `{name}`.
To filter by which benchmark a policy can talk to: call `list_policies` with `{compatible_benchmark: "<name>"}`.

## How to add a new entry (maintainer-only)

Adding to `/policy` is a manual git workflow — no agent can do it for you. The MCP server is read-only at runtime.

Steps for a plugin maintainer:
1. Run `env-generator` (then `policy-env-generator`) on the policy repo. The agent runs through 7 phases and produces a local artifact at `<repo>/.nautilus/policy-spec.json`, plus a buildable WebSocket server image.
2. Copy that JSON into this plugin repo: `mcp/nautilus/specs/policies/<name>.json`.
3. Append a row to `mcp/nautilus/data/policies.yaml` (`name`, `image`, `image_id`, `size`, `github`, `spec_path`, `compatible_benchmarks`, `status: verified`, `verified_at`, `notes`).
4. `git commit` and cut a new plugin release.

End-users running the agent on their own repos will see their local docker image build and serve correctly; they will NOT see their entry under `/policy` until a maintainer ships the curated update above.

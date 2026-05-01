---
name: nautilus
description: Show the full nautilus plugin surface — slash commands, subagents, MCP tools, hooks. Use when the user types /nautilus or asks "what can nautilus do", "nautilus help", "nautilus overview", "list nautilus features", "list nautilus commands".
---

# /nautilus — Plugin Overview

The user wants a tour of everything this plugin offers. **Print the static block below verbatim**, then append two live registry-count lines fetched from MCP. Do not paraphrase the static block — it is the canonical surface description.

## Action

1. Print the static block (everything between the `BEGIN STATIC` and `END STATIC` markers below) verbatim, omitting the markers themselves.
2. Call `mcp__plugin_nautilus_nautilus__list_benchmarks` (no args) and `mcp__plugin_nautilus_nautilus__list_policies` (no args).
3. Append a final line: `Current registry: <B> verified benchmark(s), <P> verified policy(ies).` using the `count` field from each response.

---

<!-- BEGIN STATIC -->

**nautilus** — Dockerize Python GPU repos and curate verified benchmark / policy images. Team-internal plugin.

## Slash commands

| Command | What it does |
|---|---|
| `/nautilus` | This overview. |
| `/benchmark` | Browse the benchmark registry (default lists verified). |
| `/benchmark list [verified\|unverified\|all]` | Filter listing by status. |
| `/benchmark submit` | Interactively register a new benchmark with `status: unverified`. Writes yaml + prints git commands; you push and open the PR yourself. |
| `/benchmark verify <name>` | Maintainer: flip status to `verified`, auto-fill `image_id` + `size` from `docker image inspect`. |
| `/policy` | Same surface as `/benchmark`, for policy server images. |
| `/policy list [verified\|unverified\|all]` | — |
| `/policy submit` | — (asks for `compatible_benchmarks` from a live multi-select of verified benchmarks) |
| `/policy verify <name>` | — (also reminds maintainer to confirm checkpoint info in repo README) |
| `/add-data-logger` | Drop a parameterized `data_logger.py` (TensorBoard / W&B) into a target Python project. |

## Subagents (heavy, multi-step work)

Invoke via the `Task` tool with `subagent_type='<agent-name>'`. Main thread orchestrates — subagents do not nest-dispatch.

| Agent | Purpose |
|---|---|
| `env-generator` | **Entry point** for any "dockerize \<repo\>" task. Probes the repo, generates base `docker/`, runs import smoke test, classifies as `benchmark` / `policy` / `robot` / `plain`, returns to main. |
| `benchmark-generator` | After env-generator returns `benchmark`. Renders demo + eval + tests, runs 4-tier smoke (L1/L2/L3 IL or L3 RL), captures `obs/action` spec for IL benchmarks. |
| `policy-generator` | After env-generator returns `policy`. Renders WebSocket policy server wrapping any `action = model(obs)` IL/VLA model, auto-matches benchmarks, runs smoke test. |
| `robot-generator` | Stub for ROS / Franka / RealSense. **Not implemented.** |

## MCP tools (read-only registry access)

Server: `mcp/nautilus/server.py`. Exposed under the `mcp__plugin_nautilus_nautilus__*` namespace.

| Tool | Returns |
|---|---|
| `list_benchmarks(status?, category?)` | `{count, benchmarks, formatted_table}`. Default `status="verified"`; pass `null` for all. |
| `lookup_benchmark(name)` | `{found, benchmark?}`. |
| `get_benchmark_spec(name)` | obs / action layout JSON (consumed by `policy-generator`). |
| `list_policies(status?, compatible_benchmark?)` | `{count, policies, formatted_table}`. |
| `lookup_policy(name_or_url)` | by name **or** github URL. |
| `get_policy_spec(name)` | released-checkpoint info + expected obs / action layout. |

The MCP server has **no write API**. Registry mutation goes through `shared/scripts/registry_submit.py` and `registry_verify.py`, which produce yaml diffs reviewed in git.

## Lifecycle hooks

| Hook | Effect |
|---|---|
| `SessionStart` | Inject one line: `[nautilus] benchmarks=N verified \| policies=M verified \| last update=<date>`. |
| `PostToolUse` | Truncate noisy Bash stdout to keep the conversation lean. |
| `Stop` / `SubagentStop` | Append a one-line audit entry. |

## Where to learn more

- `README.md` — architecture, layout, prerequisites, `/benchmark` and `/policy` contribution flow.
- `agents/<name>.md` — each subagent's contract, phase breakdown, exit-code semantics.
- `shared/references/{benchmark,policy}/` — decision matrices and smoke-test contracts.
- `mcp/nautilus/data/{benchmarks,policies}.yaml` — the live registry (read via MCP, never `cat` directly).

<!-- END STATIC -->

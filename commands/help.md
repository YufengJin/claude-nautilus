---
description: Show the full nautilus plugin surface — slash commands, subagents, MCP tools, hooks. Use when the user types /nautilus:help or asks "what can nautilus do", "nautilus help", "nautilus overview", "list nautilus features", "list nautilus commands".
---

# /nautilus:help — Plugin Overview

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
| `/nautilus:help` | This overview. |
| `/nautilus:benchmark` | Browse the benchmark registry (default lists verified). |
| `/nautilus:benchmark list [verified\|unverified\|all]` | Filter listing by status. |
| `/nautilus:benchmark submit` | Interactively register a new benchmark with `status: unverified`. Writes yaml + prints git commands; you push and open the PR yourself. |
| `/nautilus:benchmark verify <name>` | Maintainer: flip status to `verified`, auto-fill `image_id` + `size` from `docker image inspect`. |
| `/nautilus:policy` | Same surface as `/nautilus:benchmark`, for policy server images. |
| `/nautilus:policy list [verified\|unverified\|all]` | — |
| `/nautilus:policy submit` | — (asks for `compatible_benchmarks` from a live multi-select of verified benchmarks) |
| `/nautilus:policy verify <name>` | — (also reminds maintainer to confirm checkpoint info in repo README) |
| `/nautilus:eval policy=<name-or-url> benchmark=<name-or-url> [port=<n>]` | Cross-evaluate a policy against a benchmark end-to-end: clone both repos, env-gen + (bench-gen / policy-gen if needed) in parallel, render the obs/action adapter on the policy side, bring up both containers, run a 1-episode smoke. |
| `/nautilus:train policy=<A> (benchmark=<B> \| lerobot=<hf_id>)` | Train a policy on a benchmark's native dataset (Mode A) or a HuggingFace LeRobot dataset (Mode B). Generates `<repo>/scripts/train_<source>.py`, runs a 1-epoch smoke, writes a receipt. Does not modify policy source. |
| `/nautilus:robot` | Stub for ROS / Franka / RealSense workflows. **Not implemented.** |

## Skills (description auto-load)

| Skill | When |
|---|---|
| `karpathy-guidelines` | Code-writing rules; auto-loaded whenever you write or review code. |
| `add-data-logger` | Drop a parameterized `data_logger.py` (TensorBoard / W&B) into a target Python project. |

## Subagents (heavy, multi-step work; main thread dispatches)

Invoke via `Task('<agent-name>')`. Subagents do not nest-dispatch — main thread orchestrates.

| Agent | Purpose |
|---|---|
| `env-generator` | **Entry point** for any "dockerize \<repo\>" task. Probes the repo, generates base `docker/`, runs import smoke test, classifies as `benchmark` / `policy` / `robot` / `plain`, returns to main. |
| `benchmark-generator` | After env-generator returns `benchmark`. Renders demo + eval + tests, runs 4-tier smoke (L1/L2/L3 IL or L3 RL), captures `obs/action` spec for IL benchmarks. |
| `policy-generator` | After env-generator returns `policy`. Renders WebSocket policy server wrapping any `action = model(obs)` IL/VLA model, auto-matches benchmarks, runs smoke test. |
| `robot-generator` | Stub for ROS / Franka / RealSense. **Not implemented.** |
| `model-finetune` | Generate finetune scripts (LoRA / full / freeze) + tests for an existing repo. Asks dataset + strategy, then writes training code + DDP/FSDP config. |
| `train-generator` | Dispatched by `/nautilus:train`. Lazy-captures dataset spec (datasets/<name>.json) + policy.training block; renders a parallel training script that monkey-patches the policy trainer's dataloader factory; runs 1-epoch smoke. |

## MCP tools (read-only registry access)

Server: `mcp/nautilus/server.py`. Exposed under the `mcp__plugin_nautilus_nautilus__*` namespace.

| Tool | Returns |
|---|---|
| `list_benchmarks(status?, category?)` | `{count, benchmarks, formatted_table}`. Default `status="verified"`; pass `null` for all. |
| `lookup_benchmark(name_or_url)` | by name **or** github URL (fork-tolerant fuzzy match). `{found, benchmark?, match_type?}`. |
| `get_benchmark_spec(name)` | obs / action layout JSON (consumed by `policy-generator` and `train-generator`). |
| `list_policies(status?, compatible_benchmark?)` | `{count, policies, formatted_table}`. |
| `lookup_policy(name_or_url)` | by name **or** github URL (fork-tolerant fuzzy match). `{found, policy?, match_type?}`. |
| `get_policy_spec(name)` | released-checkpoint info + expected obs / action layout. |

The MCP server has **no write API**. Registry mutation goes through `scripts/registry/registry_submit.py` and `registry_verify.py`, which produce yaml diffs reviewed in git.

## Lifecycle hooks

Configured in `hooks/hooks.json`. Each row maps a Claude Code event to the bash script that runs it.

| Event | Script | Effect |
|---|---|---|
| `SessionStart` | `session_start_inject_registry.sh` | Inject one line: `[nautilus] benchmarks=N verified \| policies=M verified \| last update=<date>`. |
| `PreToolUse` | `pretool_safety_check.sh` | Refuse obviously-destructive Bash commands before they reach the tool. |
| `PostToolUse` | `post_tool_truncate.sh` | Truncate noisy Bash stdout to keep the conversation lean. |
| `Stop` / `SubagentStop` | `stop_audit_log.sh` | Append a one-line audit entry. |

## Where to learn more

- `README.md` — architecture, layout, prerequisites, contribution flow.
- `CLAUDE.md` — 6-layer mental model + "where things live".
- `agents/<name>.md` — each subagent's contract, phase breakdown, exit-code semantics.
- `references/{env,benchmark,policy}-generator/` — decision matrices, smoke contracts, install-plan schema, decision protocol.
- `mcp/nautilus/data/{benchmarks,policies}.yaml` — the live registry (read via MCP, never `cat` directly).

<!-- END STATIC -->

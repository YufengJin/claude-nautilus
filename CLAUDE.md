# nautilus

Plugin for dockerizing Python GPU repos and tracking verified benchmark / policy images.
Team-internal scope.

## Hard constraints (apply to ALL tasks)

1. Generated `install.md` / `history.md` / `benchmark.md` MUST be English-only — regardless of chat language.
2. Docker tags follow `yufengjin/<name>:latest` for benchmarks, `yufengjin/<name>-serve:latest` for policy servers. Do not invent new prefixes.
3. Registry access is via MCP tools (`mcp__plugin_nautilus_nautilus__*`). Never `cat registry.yaml` directly.
4. Subagents do not nest-dispatch. Main thread orchestrates `env-generator` → `(benchmark|policy|robot|model-finetune)-generator`.
5. `<repo>/.nautilus/run-log/*.md` is the per-run process log (Layer 6a engineering convention); `<repo>/{install,history,benchmark}.md` are end-of-run user-facing receipts (Layer 6b). Don't mix them.

---

## 6-layer mental model

The harness is structured as six layers with different cardinality, lifecycle, and mutability. Use this map when deciding where a new module belongs.

```
L1   AGENT (intelligence)         — Claude itself; not in code
L2   ENTRY POINTS                 — User-facing surfaces. Two flavours:
                                    · commands/<name>.md   = explicit slash /nautilus:<name>
                                    · skills/<name>/SKILL.md = description-driven auto-load (also slash-able)
L3   SUBAGENTS (roles)            — agents/<name>.md   (fresh context, isolated agent loop)
L4   TOOLS (deterministic)        — scripts/<owner>/*.py + MCP functions + Bash + Read/Write/Edit
L5   SHARED KNOWLEDGE (read-only) — templates/, references/, mcp/data/
L6a  WORKSPACE PROCESS LOGS       — <repo>/.nautilus/run-log/*.md   (per-run, append-only)
L6b  WORKSPACE RECEIPTS           — <repo>/{install,history,benchmark}.md  (end-of-run user summary)
```

Decision rules when adding a new module:

```
Q1: Does the user invoke it directly in chat?    → L2 entry point
Q2: Multi-step reasoning + decisions?            → L3 subagent
Q3: Single deterministic input → output?         → L4 tool
Q4: Read-only doc / data?
    Q4.1: Cross-repo shared?                     → L5 shared knowledge
    Q4.2: Per-run process record?                → L6a process log
    Q4.3: End-of-run user-facing summary?        → L6b receipt
```

L2 vs L3 are **not the same axis**:
- L2 asks "how does the user wake it up" (slash invocation)
- L3 asks "how is the context isolated" (fresh `messages=[]`, independent loop)
- Skills can dispatch subagents internally; subagents don't need a slash entry. The two are independent.

---

## Where things live (post-refactor)

### L2 — Entry points

- `commands/help.md` — `/nautilus:help` plugin overview
- `commands/benchmark.md` — `/nautilus:benchmark list / submit / verify`
- `commands/policy.md` — `/nautilus:policy list / submit / verify`
- `commands/robot.md` — `/nautilus:robot` (stub)
- `commands/check.md` — `/nautilus:check policy=A benchmark=B` (registry-only quick cross-validation)
- `skills/karpathy-guidelines/` — coding behaviour rules; auto-loaded whenever code is written
- `skills/add-data-logger/` — drop a parameterized `data_logger.py` (TensorBoard / W&B); auto-loaded when user mentions data logging

### L3 — Subagents (heavy, multi-step; main thread dispatches; no nesting)

- `agents/env-generator.md` — entry point for any "dockerize \<repo\>" task; renders base `docker/`, classifies
- `agents/benchmark-generator.md` — extends docker/ with simulation specifics; 4-tier smoke
- `agents/policy-generator.md` — wraps a model as WebSocket policy server
- `agents/robot-generator.md` — ROS / Franka / Realsense stub
- `agents/model-finetune.md` — write LoRA / freeze / full-finetune training script + smoke test

### L4 — Tools (deterministic CLIs and MCP functions)

```
scripts/
  env-generator/      render_base.py, classify.py
  benchmark-generator/ extend_base.py, capture_spec.py
  policy-generator/   extract_inference.py, recon_policy.py, match_benchmarks.py,
                      render_policy_server.py, extend_base_for_serve.py
  registry/           registry_submit.py, registry_verify.py
  audit/              audit_render.py
  install/            install_prerequisites.sh, install_{uv,docker,nvidia_toolkit}.sh
  common/             diff_policy_benchmark.py  (policy-gen + /nautilus:check share it)

skills/add-data-logger/scripts/  render_data_logger.py, verify_data_logger.py
```

MCP functions (read-only): `list_benchmarks`, `lookup_benchmark`, `get_benchmark_spec`, `list_policies`, `lookup_policy`, `get_policy_spec`.

### L5 — Shared knowledge (read-only)

```
templates/
  env-generator/         Dockerfile.template, compose, entrypoint, install/history templates
  benchmark-generator/   benchmark/setup, archive-base, scripts, tests
  policy-generator/      policy/Dockerfile.serve, policy_server.py.template, install/history
  model-finetune/        pytorch/, jax/

skills/add-data-logger/templates/  data_logger.py.template

references/
  benchmark-generator/   il-vs-rl-guide, decision-matrix, smoke-test-contract,
                         receipt-generation, case-studies
  policy-generator/      policy-server-contract, websocket-protocol,
                         obs-action-mapping-guide, recon-spec, mismatch-rules
  model-finetune/        pitfalls, distillation, api_mapping, tests-readme
  troubleshoot/          TS-001 ~ TS-030 (29 fix recipes) + INDEX.md + data/*.json

mcp/nautilus/data/       benchmarks.yaml, policies.yaml  (live registry)
mcp/nautilus/specs/      benchmarks/<name>.json, policies/<name>.json
```

### L6a — Process logs (per-run engineering record)

`<repo>/.nautilus/run-log/NN-<task>.md` — one short markdown per task: tool used / agent / command / one-line result. Append-only.

### L6b — Receipts (end-of-run user summary)

`<repo>/install.md`, `<repo>/history.md`, `<repo>/benchmark.md` — generated by `audit_render.py` (or equivalent) at the end of a run. English only (constraint #1).

### Hooks

- `hooks/session_start_inject_registry.sh` — one-line registry summary at session start / clear / compact
- `hooks/pretool_safety_check.sh` — refuses obviously-destructive Bash patterns (`rm -rf /`, fork bomb, mkfs, docker volume prune -f, …)
- `hooks/post_tool_truncate.sh` — truncates noisy Bash output
- `hooks/stop_audit_log.sh` — appends one-line audit entry on Stop / SubagentStop

### MCP

`mcp/nautilus/server.py` — FastMCP, 6 read-only tools. Registered in `.mcp.json`.

### Historical / archived

- `harness-refactor/` — B0-B2 refactor logs, planning docs, deprecated B2 artifacts (`render_manifest.py`, `run_task.py`, `manifest.schema.json`). Untracked. Don't ship; don't reference from runtime code.

See `README.md` for end-user / contributor instructions.

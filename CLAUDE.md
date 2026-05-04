# nautilus

Plugin for dockerizing Python GPU repos and tracking verified benchmark / policy images.
Team-internal scope.

## Hard constraints (apply to ALL tasks)

1. Generated `install.md` / `history.md` / `benchmark.md` MUST be English-only — regardless of chat language.
2. Docker tags follow `yufengjin/<name>:latest` for benchmarks, `yufengjin/<name>-serve:latest` for policy servers. Do not invent new prefixes.
3. Registry access is via MCP tools (`mcp__plugin_nautilus_nautilus__*`). Never `cat registry.yaml` directly.
4. Subagents do not nest-dispatch. Main thread orchestrates `env-generator` → `(benchmark|policy|robot|model-finetune)-generator`.
5. `<repo>/.nautilus/run-log/*.md` is the per-run process log (Layer 6a engineering convention); `<repo>/{install,history,benchmark}.md` are end-of-run user-facing receipts (Layer 6b). Don't mix them.
6. Code style across main thread AND all subagents (full reference: `skills/karpathy-guidelines/SKILL.md`):
   - **Think before coding** — state assumptions explicitly; if uncertain, ask. Don't pick silently between alternatives.
   - **Simplicity first** — minimum code that solves the problem; no speculative features, abstractions, configurability, or error handling for impossible scenarios.
   - **Surgical changes** — touch only what the task requires; don't "improve" adjacent code, refactor things that aren't broken, or remove pre-existing dead code unless asked.
   - **Goal-driven execution** — define verifiable success criteria up front; loop until the verification check passes. Weak criteria like "make it work" are not acceptable.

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
- `commands/eval.md` — `/nautilus:eval policy=A benchmark=B` (end-to-end orchestrator: clone, env-gen x2, bench-gen + policy-gen naive, render adapter, 1-episode smoke)
- `commands/train.md` — `/nautilus:train policy=A (benchmark=B | lerobot=<hf_id>)` (parallel training script + 1-epoch smoke; reuses `<slug>:local`; does not modify policy source)
- `skills/karpathy-guidelines/` — coding behaviour rules; auto-loaded whenever code is written
- `skills/add-data-logger/` — drop a parameterized `data_logger.py` (TensorBoard / W&B); auto-loaded when user mentions data logging

### L3 — Subagents (heavy, multi-step; main thread dispatches; no nesting)

- `agents/env-generator.md` — entry point for any "dockerize \<repo\>" task; renders base `docker/`, classifies
- `agents/benchmark-generator.md` — extends docker/ with simulation specifics; 4-tier smoke
- `agents/policy-generator.md` — wraps a model as WebSocket policy server
- `agents/robot-generator.md` — ROS / Franka / Realsense stub
- `agents/model-finetune.md` — write LoRA / freeze / full-finetune training script + smoke test
- `agents/train-generator.md` — `/nautilus:train` workhorse: lazy-captures dataset spec + policy.training; renders parallel `scripts/train_<source>.py` (mode A benchmark-native or mode B lerobot-hf); 1-epoch smoke + receipt

### L4 — Tools (deterministic CLIs and MCP functions)

```
scripts/
  env-generator/      render_base.py, smoke_test.py
  benchmark-generator/ capture_spec.py
  policy-generator/   extract_inference.py, match_benchmarks.py,
                      render_policy_server.py, extend_base_for_serve.py
  train-generator/    render_train_script.py, render_mapper.py,
                      capture_dataset_spec.py, capture_policy_training.py,
                      run_smoke.py
  registry/           registry_submit.py, registry_verify.py
  audit/              audit_render.py
  install/            install_prerequisites.sh, install_{uv,docker,nvidia_toolkit}.sh

skills/add-data-logger/scripts/  render_data_logger.py, verify_data_logger.py
```

MCP functions (read-only): `list_benchmarks`, `lookup_benchmark`, `get_benchmark_spec`, `list_policies`, `lookup_policy`, `get_policy_spec`.

### L5 — Shared knowledge (read-only)

```
templates/
  env-generator/         Dockerfile.template, compose, entrypoint, check_prereqs.sh.template,
                         install/history templates, setup.sh.isaacgym.template,
                         vulkan/{nvidia_icd,nvidia_layers}.json
  benchmark-generator/   benchmark.md, history.md,
                         scripts/{run_demo, run_eval.py.{il,rl}, train_rl_policy.py.dispatcher,
                                  train_rl_policy_sb3, conf/{ppo,sac,td3}.yaml}.template, tests/
  policy-generator/      Dockerfile.serve_extension, docker-compose.serve.yaml,
                         policy_server.py.template (cross-eval),
                         policy_server_naive.py.template (current naive flow),
                         install.md{,.naive}.template, history.md{,.naive}.template
  cross-eval/            cross-eval-report.md.template (end-of-run receipt for /nautilus:eval)
  train-generator/       train_benchmark.py.template (mode A), train_lerobot.py.template (mode B),
                         install.md.template, train.md.template
  model-finetune/        pytorch/, jax/

skills/add-data-logger/templates/  data_logger.py.template

references/
  env-generator/         decision-protocol, install-plan-schema
  benchmark-generator/   il-vs-rl-guide, decision-matrix, smoke-test-contract,
                         receipt-generation, case-studies
  policy-generator/      policy-server-contract, policy-websocket-protocol,
                         cross-eval-classification, obs-action-mapping-guide
  train-generator/       dataset-modes, mapping-rules, smoke-contract
  model-finetune/        pitfalls, distillation, api_mapping, tests-readme

mcp/nautilus/data/       benchmarks.yaml, policies.yaml  (live registry)
mcp/nautilus/specs/      benchmarks/<name>.json, policies/<name>.json,
                         datasets/<name>.json  (lazily captured by /nautilus:train)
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

# nautilus

Plugin for dockerizing Python GPU repos and tracking verified benchmark/policy images.
Team-internal scope.

## Hard constraints (apply to ALL tasks)

1. Generated `install.md` / `history.md` / `benchmark.md` MUST be English-only — regardless of chat language.
2. Docker tags follow `yufengjin/<name>:latest` for benchmarks, `yufengjin/<name>-serve:latest` for policy servers. Do not invent new prefixes.
3. Registry access is via MCP tools (`mcp__nautilus__*`). Never `cat registry.yaml` directly.
4. Subagents do not nest-dispatch. Main thread orchestrates `env-generator` → `(benchmark|policy|robot)-generator`.

## Where things live

- `skills/nautilus/` — `/nautilus` plugin overview / help (slash commands, agents, MCP tools, hooks)
- `skills/karpathy-guidelines/` — coding behavior guide (auto-loaded)
- `skills/{benchmark,policy}/` — `/benchmark` & `/policy` slash commands; each dispatches `list / submit / verify` sub-actions
- `skills/add-data-logger/` — `/add-data-logger` for dropping a parameterized DataLogger into a project
- `skills/model-finetune/` — finetune any PyTorch / JAX network (full / LoRA / freeze backbone) with single-GPU + DDP/FSDP2 / jax.Mesh templates
- `agents/*.md` — heavy workflows (env-generator, benchmark-generator, policy-generator, robot-generator)
- `mcp/nautilus/` — single source of truth for benchmark + policy registries
- `hooks/` — SessionStart summary, PostToolUse truncate (heavy Bash), Stop / SubagentStop audit
- `shared/templates/`, `shared/references/`, `shared/scripts/` — used by subagents via Read / Bash

See README.md for the full per-component contract.

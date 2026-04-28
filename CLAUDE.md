# nautilus

Plugin for dockerizing Python GPU repos and tracking verified benchmark/policy images.
Team-internal scope.

## Hard constraints (apply to ALL tasks)

1. Generated `install.md` / `history.md` / `benchmark.md` MUST be English-only — regardless of chat language.
2. Docker tags follow `yufengjin/<name>:latest` for benchmarks, `yufengjin/<name>-serve:latest` for policy servers. Do not invent new prefixes.
3. Registry access is via MCP tools (`mcp__nautilus__*`). Never `cat registry.yaml` directly.
4. Subagents do not nest-dispatch. Main thread orchestrates `env-generator` → `(benchmark|policy|robot)-env-generator`.

## Where things live

- `skills/karpathy-guidelines/` — coding behavior guide (auto-loaded)
- `skills/{benchmark,policy}/` — `/benchmark` & `/policy` slash commands (thin wrappers around MCP tools)
- `agents/*.md` — heavy workflows (env-generator, benchmark-env-generator, policy-env-generator, robot-env-generator)
- `mcp/nautilus/` — single source of truth for benchmark + policy registries
- `hooks/` — SessionStart summary, PostToolUse truncate (heavy Bash), Stop / SubagentStop audit
- `shared/templates/`, `shared/references/`, `shared/scripts/` — used by subagents via Read / Bash

See README.md for the full per-component contract.

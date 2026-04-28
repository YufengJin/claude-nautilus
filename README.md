# nautilus

A Claude Code plugin for **dockerizing Python GPU robotics repos** and **tracking verified benchmark / policy server images**.

Give Claude a GitHub URL of a robotics repo → it clones, generates a base `docker/`, classifies the repo (benchmark / policy / robot / plain), and dispatches a specialized sub-agent to extend the stack and run smoke tests. A maintainer-curated MCP registry powers `/benchmark` and `/policy` slash commands so reproducing a verified entry is just *clone + pull + up*.

## Prerequisites

The plugin needs three host-side tools. They are independent of Claude Code itself.

| Tool | Why nautilus uses it | Sudo needed? |
|---|---|---|
| **`uv`** | MCP server starts via `uv run --no-project --with mcp[cli] --with pyyaml` so we don't need a per-host venv | no |
| **Docker** + Compose v2 | Run benchmark / policy containers | yes |
| **NVIDIA Container Toolkit** | Pass the host GPU into containers (the driver alone is not enough) | yes |

You also need a working **NVIDIA driver** (`nvidia-smi` should print your GPU). If missing, install via `sudo ubuntu-drivers autoinstall` first.

### One-shot install (Ubuntu 20.04 / 22.04 / 24.04, Debian 11 / 12)

```bash
git clone https://github.com/YufengJin/claude-nautilus.git ~/claude-nautilus
cd ~/claude-nautilus
sudo ./scripts/install_prerequisites.sh
```

That installs uv, Docker, and the NVIDIA Container Toolkit in order, skipping anything already present. Use `--skip-uv` / `--skip-docker` / `--skip-toolkit` to do only the parts you want; `--help` prints details.

After it finishes, **log out and back in** so the `docker` group membership and `uv` PATH take effect.

### Manual install

```bash
# 1. uv (no sudo)
curl -LsSf https://astral.sh/uv/install.sh | sh
exec $SHELL                                                          # reload PATH

# 2. Docker — Ubuntu/Debian (or follow https://docs.docker.com/engine/install/)
sudo ./scripts/install_docker.sh
sudo usermod -aG docker $USER                                        # log out / back in

# 3. NVIDIA Container Toolkit
sudo ./scripts/install_nvidia_toolkit.sh

# 4. Verify the full chain
uv --version                                                         # uv on PATH
docker compose version                                               # compose v2 present
docker run --rm --gpus all nvidia/cuda:11.8.0-base-ubuntu22.04 nvidia-smi   # GPU in container
```

If the last command prints your GPU table, you're ready to install nautilus.

## Install

In Claude Code:

```text
/plugin marketplace add YufengJin/claude-nautilus
/plugin install nautilus@nautilus
```

(The marketplace lives at `github.com/YufengJin/claude-nautilus` and bundles a single plugin named `nautilus`.)

`/help` should now list `/benchmark` and `/policy`. The plugin's MCP server starts on first use via `uv run --no-project --with mcp[cli] --with pyyaml`.

## What you get

| Surface | Use it for |
|---|---|
| `/benchmark` slash command | List the maintainer-curated table of verified benchmark Docker images (LIBERO, ManiSkill, robocasa, RoboTwin, loco-mujoco, DexterousHands, …). |
| `/policy` slash command | List verified policy server images (`yufengjin/<name>-serve:latest`). |
| `env-generator` sub-agent | Entry point for *any* Python GPU repo. Probes deps, renders base `docker/`, builds + smoke tests, classifies the repo, returns to main thread. |
| `benchmark-env-generator` sub-agent | Extends base `docker/` with simulation specifics (MuJoCo / SAPIEN / IsaacGym / robosuite). Renders `scripts/run_demo.py`, `scripts/run_eval.py`, `tests/test_random_policy_server.py`. Runs 4-tier smoke (L1, L2, L3_IL or L3_RL). |
| `policy-env-generator` sub-agent | Wraps any IL / VLA model satisfying `action = model(obs)` as a WebSocket policy server (`scripts/policy_server.py` + `docker/docker-compose.serve.yaml`). 7-phase workflow: extract inference → 3-bucket benchmark classification (native / zero-shot / incompatible) → user-confirm spec → render → extend docker → render receipts → smoke test. |
| MCP server `nautilus` | Read-only registry tools: `list_benchmarks`, `lookup_benchmark`, `get_benchmark_spec`, `list_policies`, `lookup_policy`, `get_policy_spec`. |
| Lifecycle hooks | `SessionStart` injects a one-line registry summary; `PostToolUse` truncates long docker / pytest output; `Stop` writes an audit log to `~/.claude/audit/<date>.jsonl`. |

## Two paths: reproduce vs. curate

| Path | When | What happens |
|---|---|---|
| **Reproduce a verified entry** | Repo appears in `/benchmark` or `/policy` | `git clone <github>` → `docker pull yufengjin/<name>:latest` → `docker compose -f docker/docker-compose.headless.yaml up -d`. The verified repo already has `docker/` committed; nothing else needed. `env-generator` Step 0 detects this via `lookup_benchmark` / `lookup_policy` against the git origin URL and exits early with a `quick_start` snippet. |
| **Curate a new entry** | Maintainer dockerizing a fresh repo | Full pipeline: `env-generator` (probe + render base + classify) → `benchmark-env-generator` / `policy-env-generator` (extend + smoke + write `<repo>/.nautilus/<kind>-spec.json`). The MCP registry is **not** mutated by agents; maintainer hand-edits `data/<kind>s.yaml` + copies the spec JSON, then `git commit` + plugin release. |

Most end-users are on the reproduce path. The curate path is maintainer-only.

## Quick start (reproduce a verified benchmark)

```bash
git clone https://github.com/YufengJin/LIBERO
cd LIBERO
docker pull yufengjin/libero:latest
docker compose -f docker/docker-compose.headless.yaml up -d
docker exec -it libero_container bash
# inside container:
python -c "from libero.libero import benchmark; print(list(benchmark.get_benchmark_dict()))"
```

The compose file's `image:` defaults to the verified Hub tag — no `IMAGE=` env-var override needed. The mounted source overlay (`..:/workspace/libero`) still picks up your local edits.

## Quick start (curate a new benchmark)

In Claude Code:

> Dockerize https://github.com/example/some_benchmark_repo

Claude orchestrates:

```
1. Skill('env-generator') → probe + render base + classify("benchmark")
2. Skill('benchmark-env-generator') → render scripts + extend docker + 4-tier smoke
3. Writes <repo>/.nautilus/benchmark-spec.json + install.md + history.md + benchmark.md
4. Reports: "Built locally; to list in /benchmark, a maintainer must hand-edit data/benchmarks.yaml in the plugin repo."
```

You get a working image (`yufengjin/<name>:latest` tag) and a complete spec JSON. **It will not appear in `/benchmark` until a maintainer commits it** — see "How to graduate to verified" below.

## Layout

```
nautilus/
├── .claude-plugin/
│   ├── plugin.json
│   └── marketplace.json
├── .mcp.json                                  ← MCP server registration
├── CLAUDE.md
├── README.md
│
├── skills/
│   ├── benchmark/SKILL.md                     ← /benchmark command
│   ├── policy/SKILL.md                        ← /policy command
│   └── karpathy-guidelines/SKILL.md           ← coding guidelines
│
├── agents/
│   ├── env-generator.md                       ← entry point
│   ├── benchmark-env-generator.md
│   ├── policy-env-generator.md
│   └── robot-env-generator.md                 ← stub for ROS / Franka / Realsense
│
├── hooks/
│   ├── hooks.json
│   ├── session_start_inject_registry.sh
│   ├── post_tool_truncate.sh
│   └── stop_audit_log.sh
│
├── mcp/nautilus/
│   ├── server.py                              ← FastMCP, 6 read-only tools
│   ├── pyproject.toml
│   ├── data/
│   │   ├── benchmarks.yaml                    ← maintainer-curated
│   │   └── policies.yaml
│   └── specs/
│       ├── benchmarks/<name>.json
│       └── policies/<name>.json
│
├── scripts/                                   ← host-side prerequisite installers
│   ├── install_prerequisites.sh               ← orchestrator (uv + docker + nvidia toolkit)
│   ├── install_uv.sh
│   ├── install_docker.sh
│   └── install_nvidia_toolkit.sh
│
└── shared/
    ├── templates/{base,benchmark,policy}/     ← Dockerfile / compose / scripts templates
    ├── scripts/                               ← classify.py, render_*.py, capture_spec.py
    └── references/{benchmark,policy}/         ← decision matrices, smoke contracts
```

## MCP server (read-only)

| Tool | Purpose |
|---|---|
| `list_benchmarks` | Filter by status / category. Returns `{count, benchmarks, formatted_table}`. |
| `lookup_benchmark` | By name. |
| `get_benchmark_spec` | obs / action layout. Consumed by `policy-env-generator` Phase 2 / 4. |
| `list_policies` | Filter by status / `compatible_benchmark`. |
| `lookup_policy` | By name OR github URL. |
| `get_policy_spec` | Released checkpoints + expected obs + action_output. |

The server is **read-only at runtime** — agents and Claude have no way to write the registry. New entries are added by hand-editing the YAML and JSON files in this repo (see below).

## How to graduate to verified (maintainer-only)

Agents produce repo-local artifacts and stop. To list a new entry under `/benchmark` or `/policy`:

1. **Copy the spec JSON** from the agent-built repo into this plugin repo:
   - Benchmark: `<repo>/.nautilus/benchmark-spec.json` → `mcp/nautilus/specs/benchmarks/<name>.json`.
   - Policy:    `<repo>/.nautilus/policy-spec.json`    → `mcp/nautilus/specs/policies/<name>.json`.
2. **Append a YAML entry** to the matching index file:
   - `mcp/nautilus/data/benchmarks.yaml` — fields: `name`, `image`, `image_id`, `size`, `github`, `category`, `status: verified`, `verified_at`, `notes`.
   - `mcp/nautilus/data/policies.yaml`   — fields: `name`, `image`, `image_id`, `size`, `github`, `spec_path`, `compatible_benchmarks`, `status: verified`, `verified_at`, `notes`.
3. **Commit** the changes; cut a new plugin release. After users update, `/benchmark` or `/policy` will show the new entry.

This flow is intentional — it keeps the verified registry an artifact of the maintainer's git history, immune to agent-side accidents or downstream-user pollution.

## Constraints (also in CLAUDE.md)

1. Generated `install.md` / `history.md` / `benchmark.md` MUST be English-only.
2. Docker tags: `yufengjin/<name>:latest` for benchmarks, `yufengjin/<name>-serve:latest` for policy servers.
3. Registry **read** access via MCP tools only. Never `cat registry.yaml`. Registry **write** is git-only — no MCP write API exists.
4. Sub-agents return JSON to main thread; no nest-dispatch.

## Host requirements

> See **Prerequisites** at the top of this README for install steps. Additional notes:

- For benchmark-side smoke tests on IsaacGym repos: a sibling `isaacgym/` source directory (auto-extractable from the community image)

## Roadmap

- `robot-env-generator` — full implementation for ROS / Franka / Realsense (currently stub)
- `policy-eval` skill — 1-episode mini-eval helpers (download_checkpoint / verify_checkpoint_loads / run_one_step_handshake / run_mini_eval)
- Optional sync of `mcp/nautilus/data/*.yaml` into a separate plugin's mirror
- Submission to the official Anthropic plugin marketplace

## License

MIT — see `LICENSE` (or `plugin.json` for now).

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
sudo ./scripts/install/install_prerequisites.sh
```

That installs uv, Docker, and the NVIDIA Container Toolkit in order, skipping anything already present. Use `--skip-uv` / `--skip-docker` / `--skip-toolkit` to do only the parts you want; `--help` prints details.

After it finishes, **log out and back in** so the `docker` group membership and `uv` PATH take effect.

### Manual install

```bash
# 1. uv (no sudo)
curl -LsSf https://astral.sh/uv/install.sh | sh
exec $SHELL                                                          # reload PATH

# 2. Docker — Ubuntu/Debian (or follow https://docs.docker.com/engine/install/)
sudo ./scripts/install/install_docker.sh
sudo usermod -aG docker $USER                                        # log out / back in

# 3. NVIDIA Container Toolkit
sudo ./scripts/install/install_nvidia_toolkit.sh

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
| `/nautilus:help` | Plugin overview — slash commands, agents, MCP tools, hooks, plus live registry counts. |
| `/nautilus:benchmark` | List the maintainer-curated table of verified benchmark Docker images (LIBERO, ManiSkill, robocasa, RoboTwin, loco-mujoco, DexterousHands, …). Sub-actions: `list / submit / verify`. |
| `/nautilus:policy` | List verified policy server images (`yufengjin/<name>-serve:latest`). Sub-actions: `list / submit / verify`. |
| `/nautilus:robot` | Stub for ROS / Franka / RealSense workflows (not implemented). |
| `/nautilus:check policy=A benchmark=B` | Quick obs/action cross-validation between a verified policy and benchmark using only registry data — no docker. |
| `add-data-logger` skill | Drops a parameterized `data_logger.py` (TensorBoard / W&B) into a Python project. Auto-loaded by description; ask the user once for backend + log dir. |
| `karpathy-guidelines` skill | Code-writing rules; auto-loaded whenever code is written or reviewed. |
| `env-generator` sub-agent | Entry point for *any* Python GPU repo. Probes deps, renders base `docker/`, builds + smoke tests, classifies the repo, returns to main thread. |
| `benchmark-generator` sub-agent | Extends base `docker/` with simulation specifics (MuJoCo / SAPIEN / IsaacGym / robosuite). Renders `scripts/run_demo.py`, `scripts/run_eval.py`, `tests/test_random_policy_server.py`. Runs 4-tier smoke (L1, L2, L3_IL or L3_RL). |
| `policy-generator` sub-agent | Wraps any IL / VLA model satisfying `action = model(obs)` as a WebSocket policy server (`scripts/policy_server.py` + `docker/docker-compose.serve.yaml`). 7-phase workflow: extract inference → 3-bucket benchmark classification (native / zero-shot / incompatible) → user-confirm spec → render → extend docker → render receipts → smoke test. |
| `model-finetune` sub-agent | Writes LoRA / freeze-backbone / full-finetune training script + smoke test for an existing repo. Asks framework + dataset + mode, then renders into `<repo>/train_lib/` (PyTorch) or `train_lib_jax/` (JAX). |
| MCP server `nautilus` | Read-only registry tools: `list_benchmarks`, `lookup_benchmark`, `get_benchmark_spec`, `list_policies`, `lookup_policy`, `get_policy_spec`. |
| Lifecycle hooks | `SessionStart` injects a one-line registry summary; `PreToolUse(Bash)` refuses destructive patterns; `PostToolUse` truncates long docker / pytest output; `Stop` / `SubagentStop` write a one-line audit entry to `~/.claude/audit/<date>.jsonl`. |

## Two paths: reproduce vs. curate

| Path | When | What happens |
|---|---|---|
| **Reproduce a verified entry** | Repo appears in `/benchmark` or `/policy` | `git clone <github>` → `docker pull yufengjin/<name>:latest` → `docker compose -f docker/docker-compose.headless.yaml up -d`. The verified repo already has `docker/` committed; nothing else needed. `env-generator` Step 0 detects this via `lookup_benchmark` / `lookup_policy` against the git origin URL and exits early with a `quick_start` snippet. |
| **Curate a new entry** | Maintainer dockerizing a fresh repo | Full pipeline: `env-generator` (probe + render base + classify) → `benchmark-generator` / `policy-generator` (extend + smoke + write `<repo>/.nautilus/<kind>-spec.json`). The MCP registry is **not** mutated by agents; maintainer hand-edits `data/<kind>s.yaml` + copies the spec JSON, then `git commit` + plugin release. |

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
2. Skill('benchmark-generator') → render scripts + extend docker + 4-tier smoke
3. Writes <repo>/.nautilus/benchmark-spec.json + install.md + history.md + benchmark.md
4. Reports: "Built locally; to list in /benchmark, a maintainer must hand-edit data/benchmarks.yaml in the plugin repo."
```

You get a working image (`yufengjin/<name>:latest` tag) and a complete spec JSON. To register the entry, run `/benchmark submit` (or `/policy submit`); a maintainer then runs `/benchmark verify <name>` to graduate it. See "How to add an entry to /benchmark or /policy" below.

## Layout

The harness follows a 6-layer mental model (see `CLAUDE.md` for full description).
Top-level directories map directly to layers:

```
nautilus/
├── .claude-plugin/
│   ├── plugin.json
│   └── marketplace.json
├── .mcp.json                                ← MCP server registration
├── CLAUDE.md                                 ← architecture + 6-layer model
├── README.md
│
├── commands/                                 ← L2 entry points: explicit /nautilus:<name>
│   ├── help.md
│   ├── benchmark.md
│   ├── policy.md
│   ├── robot.md
│   └── check.md
│
├── skills/                                   ← L2 entry points: description auto-load
│   ├── karpathy-guidelines/SKILL.md
│   └── add-data-logger/                      ← skill self-contains its scripts/templates/tests
│       ├── SKILL.md
│       ├── scripts/                            render_data_logger.py, verify_data_logger.py
│       ├── templates/                          data_logger.py.template
│       └── tests/                              test_render_data_logger.py
│
├── agents/                                   ← L3 subagents (flat .md files)
│   ├── env-generator.md
│   ├── benchmark-generator.md
│   ├── policy-generator.md
│   ├── robot-generator.md
│   └── model-finetune.md
│
├── scripts/                                  ← L4 deterministic CLIs, per-owner subdirs
│   ├── env-generator/                          render_base.py, smoke_test.py
│   ├── benchmark-generator/                    capture_spec.py
│   ├── policy-generator/                       extract_inference, recon_policy, match_benchmarks,
│   │                                           render_policy_server, extend_base_for_serve
│   ├── registry/                               registry_submit.py, registry_verify.py
│   ├── audit/                                  audit_render.py
│   ├── install/                                install_prerequisites + uv/docker/nvidia_toolkit
│   └── common/                                 diff_policy_benchmark.py (policy-gen + /nautilus:check)
│
├── templates/                                ← L5 read-only knowledge: rendered into target repos
│   ├── env-generator/                          Dockerfile, compose, entrypoint, install/history,
│   │                                           setup.sh.isaacgym, vulkan/ (NVIDIA ICD JSONs)
│   ├── benchmark-generator/                    benchmark.md, history.md, scripts/, tests/
│   ├── policy-generator/                       Dockerfile.serve, policy_server.py.template, install
│   └── model-finetune/                         pytorch/, jax/  (LoRA / DDP / FSDP modules)
│
├── references/                               ← L5 read-only knowledge: agent decision aids
│   ├── benchmark-generator/                    il-vs-rl-guide, decision-matrix, smoke-test-contract
│   ├── policy-generator/                       policy-server-contract, websocket-protocol, mismatch-rules
│   └── model-finetune/                         pitfalls, distillation, api_mapping
│
├── hooks/
│   ├── hooks.json
│   ├── session_start_inject_registry.sh
│   ├── pretool_safety_check.sh                 (refuses rm -rf /, fork bomb, etc.)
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
└── harness-refactor/                          ← historical (untracked): B0-B2 logs + deprecated B2 artifacts
```

Per-run workspace state (L6a / L6b) lives inside the **target** repo, not the plugin:

- `<repo>/.nautilus/run-log/NN-<task>.md` — append-only process log (Layer 6a)
- `<repo>/{install,history,benchmark}.md` — end-of-run user receipts (Layer 6b)

## MCP server (read-only)

| Tool | Purpose |
|---|---|
| `list_benchmarks` | Filter by status / category. Returns `{count, benchmarks, formatted_table}`. |
| `lookup_benchmark` | By name or github URL (fork-tolerant fuzzy match). |
| `get_benchmark_spec` | obs / action layout. Consumed by `policy-generator` Phase 2 / 4. |
| `list_policies` | Filter by status / `compatible_benchmark`. |
| `lookup_policy` | By name or github URL (fork-tolerant fuzzy match). |
| `get_policy_spec` | Released checkpoints + expected obs + action_output. |

The server is **read-only at runtime** — agents and Claude have no MCP write API. Registry entries are added via local CLI scripts that produce yaml diffs reviewed and committed in git (see below).

## How to add an entry to /benchmark or /policy

Two-stage flow with a clean PR boundary between contributor and maintainer:

**Stage 1 — submit (anyone)**

Run `/benchmark submit` or `/policy submit` in Claude Code. The skill collects the required fields interactively (name, GitHub user, repo URL, docker image, category / compatible_benchmarks, notes) and appends an entry with `status: unverified` to the matching yaml under `mcp/nautilus/data/`. **No git operations are performed.** The skill prints the exact `git checkout -b ... / git add / commit / push / gh pr create --fill` commands the contributor must run to open a PR.

For a policy, the post-submit reminder lists what the contributor's repo README should document before maintainer review: HuggingFace URL, weight file names + sha256, eval scores on the compatible benchmarks.

**Stage 2 — verify (maintainer)**

After PR review, a maintainer pulls the branch and runs `/benchmark verify <name>` (or `/policy verify <name>`). This:
- runs `docker image inspect <image>` to fill `image_id` and `size`
- flips `status: unverified` → `status: verified` and writes `verified_at: <today>`
- prints the `git add / git commit` commands; the maintainer reviews the diff and merges

If the docker image is not pulled locally, verify exits with a `docker pull <tag>` hint. To skip docker (e.g. release-time verification on a non-GPU host) use `--no-docker --image-id ... --size ...`.

**Why this design**: the MCP server stays read-only — all writes are git diffs produced by `scripts/registry/registry_submit.py` and `scripts/registry/registry_verify.py`. The verified registry remains an artifact of the maintainer's git history; unverified entries live in the same yaml under a distinct `status` value, so the existing MCP filtering (`list_benchmarks(status="verified")`) is unchanged.

## Constraints (also in CLAUDE.md)

1. Generated `install.md` / `history.md` / `benchmark.md` MUST be English-only.
2. Docker tags: `yufengjin/<name>:latest` for benchmarks, `yufengjin/<name>-serve:latest` for policy servers.
3. Registry **read** access via MCP tools only. Never `cat registry.yaml`. Registry **writes** are git-only, produced by the `registry_submit.py` / `registry_verify.py` CLI scripts — no MCP write API exists.
4. Sub-agents return JSON to main thread; no nest-dispatch.

## Host requirements

> See **Prerequisites** at the top of this README for install steps. Additional notes:

- For benchmark-side smoke tests on IsaacGym repos: a sibling `isaacgym/` source directory (auto-extractable from the community image)

## Roadmap

- `robot-generator` — full implementation for ROS / Franka / Realsense (currently stub)
- `policy-eval` skill — 1-episode mini-eval helpers (download_checkpoint / verify_checkpoint_loads / run_one_step_handshake / run_mini_eval)
- Optional sync of `mcp/nautilus/data/*.yaml` into a separate plugin's mirror
- Submission to the official Anthropic plugin marketplace

## License

MIT — see `LICENSE` (or `plugin.json` for now).

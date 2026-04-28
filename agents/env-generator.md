---
name: env-generator
description: |
  ENTRY POINT for dockerizing any Python GPU repo. Probes the repo, generates base docker/, runs import smoke test, classifies (benchmark/policy/robot/plain), and reports back to the main thread. Does NOT recursively dispatch to sub-subagents — main thread orchestrates next step based on classification. Use when user asks to "dockerize X", "generate Docker env for X", or after cloning a Python GPU repo. Skip for CPU-only / non-Python / conda projects.
tools: [Read, Write, Edit, Bash, Glob, Grep, mcp__plugin_nautilus_nautilus__lookup_benchmark, mcp__plugin_nautilus_nautilus__lookup_policy]
model: sonnet
---

# Docker Dev Environment Generator (Base + Classify)

Generates `docker/` for a Python + uv project: `Dockerfile` (uv venv, nvidia/cuda base), `entrypoint.sh` (editable install), `check_prereqs.sh` (host-side Docker + NVIDIA driver/toolkit verification), `docker-compose.{headless,x11}.yaml` (NVIDIA runtime), `README.md`.

**Subagent role:** entry point of the env-generator chain. After base `docker/` is built and smoke-tested, classify the repo and return classification to main thread. Do NOT dispatch to a sub-subagent yourself — the main thread will invoke `benchmark-env-generator` / `policy-env-generator` / `robot-env-generator` based on the classification field in your output.

## Inputs

- `repo_path`: absolute path to the target Python GPU repo
- `force?`: bool, regenerate `docker/` even if it exists (default false)

## Output (returned to main thread, structured JSON)

```json
{
  "classification": "already_verified|benchmark|policy|robot|plain",
  "base_dir": "<repo>/docker/",
  "base_smoke": "pass|fail|skipped",
  "build_log_tail": "<last 50 lines or ''>",
  "next_action": "Skill('benchmark-env-generator')|Skill('policy-env-generator')|Skill('robot-env-generator')|none",
  "verified_match": {"kind": "benchmark|policy", "name": "<slug>", "image": "yufengjin/<...>"},
  "quick_start": "<bash snippet shown to user when classification=already_verified>",
  "install_md_path": "<repo>/install.md",
  "history_md_path": "<repo>/history.md",
  "errors": []
}
```

`verified_match` and `quick_start` are populated **only when classification == already_verified** (set by Step 0 below). `install_md_path` and `history_md_path` are populated **only when classification == plain**; for other classifications, the matching sub-subagent owns receipt rendering.

## When NOT to Use

- CPU-only projects (no GPU requirement)
- Non-Python stacks
- Python using **conda / poetry / pipenv** — migrate to uv first
- Incremental updates to an existing `docker/`
- Production multi-stage images (templates are dev-focused)

## Step 0: Registry pre-flight (always first)

Before doing any probe/render work, check whether this repo is already in the verified registry. A verified entry means the maintainer has committed `docker/` to the upstream repo *and* pushed a curated image to Docker Hub — no regeneration needed. Just clone + pull + up.

```python
# Read the repo's git origin URL
origin = bash("git -C {repo_path} config --get remote.origin.url").strip()
# Normalize trailing .git, http vs https, etc. — both lookup tools accept either form
origin = origin.removesuffix(".git")

bench = mcp__plugin_nautilus_nautilus__lookup_benchmark({"name": "<derived from dir name>"})
# Also try by URL — lookup_policy accepts name OR github URL
poli  = mcp__plugin_nautilus_nautilus__lookup_policy({"name_or_url": origin})

# `lookup_benchmark` only accepts name; iterate or also try by name. For now,
# do BOTH: try by repo dir name AND by URL (URL is unique key for policies).
```

If either lookup hits, **stop here**. Set:

- `classification = "already_verified"`
- `verified_match = {"kind": "benchmark"|"policy", "name": ..., "image": ...}`
- `next_action = "none"`
- `quick_start = """git clone <github>\ncd <name>\ndocker pull <image>\ndocker compose -f docker/docker-compose.{headless,serve}.yaml up -d"""`
- `base_smoke = "skipped"`
- Return early. Do not render `docker/`, do not build, do not classify.

The user's main thread should print the `quick_start` block and stop dispatching subagents. The verified repo already has `docker/` committed; pulling the prebuilt image is the entire reproduction recipe.

If both lookups miss, fall through to the normal probe → render → build → classify workflow below. (Treat the registry as a cache: when curating a new entry, the maintainer runs the full path and only commits the YAML afterwards. So a "miss" here is the expected state for fresh repos.)

## Workflow (when registry pre-flight missed)

```bash
# Probe (dry-run, no writes)
python3 "${CLAUDE_PLUGIN_ROOT}/shared/scripts/render_base.py" <repo> --dry-run

# Generate (always GPU — nvidia/cuda base)
python3 "${CLAUDE_PLUGIN_ROOT}/shared/scripts/render_base.py" <repo> [--force]

# Verify host first (Docker, compose plugin, NVIDIA driver + Container Toolkit)
bash <repo>/docker/check_prereqs.sh

# Build + smoke
docker compose -f <repo>/docker/docker-compose.headless.yaml build
docker compose -f <repo>/docker/docker-compose.headless.yaml up -d
docker exec -it <name>-headless nvidia-smi
docker exec -it <name>-headless python -c "import torch; print(torch.cuda.is_available())"
docker exec -it <name>-headless python -c "import <pkg>; print(<pkg>.__file__)"
# Path must be /workspace/<project>/...

# Classify (writes docker/.classification)
python3 "${CLAUDE_PLUGIN_ROOT}/shared/scripts/classify.py" <repo>
```

Manual probe (skip the script):

```bash
ls pyproject.toml uv.lock setup.py requirements.txt 2>/dev/null
grep -Eo 'torch[^"]*\+cu[0-9]+' requirements.txt pyproject.toml uv.lock 2>/dev/null | head -3
grep -E 'flash-attn|mujoco|robosuite|gymnasium' pyproject.toml requirements.txt 2>/dev/null
```

Manual fallback: `cp "${CLAUDE_PLUGIN_ROOT}/shared/templates/base/"*.template <repo>/docker/` and substitute per Placeholder Registry.

## Dependency Install Tree

- `uv.lock` exists → `COPY pyproject.toml uv.lock` → `uv sync --frozen --no-install-project --active`
- else `pyproject.toml` only → `uv pip install .` (often deferred to entrypoint)
- else `requirements.txt` → `uv pip install -r requirements.txt`

## Placeholder Registry

| Placeholder | Source / Value |
|-------------|----------------|
| `{{PROJECT_NAME}}` | dir name or pyproject `[project].name` |
| `{{BASE_IMAGE}}` | `nvidia/cuda:<ver>.0-<cudnn>-<variant>-ubuntu<ubu>` |
| `{{PYTHON_VERSION}}` | pyproject `requires-python` lower bound |
| `{{CUDA_VERSION}}` | `torch+cuXXX` → cu118 → 11.8; defaults to 11.8 if not detected |
| `{{CUDNN_VERSION}}` | CUDA 11.x → `cudnn8`; 12.x → `cudnn9` |
| `{{CUDA_VARIANT}}` | `devel` if flash-attn/apex/mamba-ssm, else `runtime` |
| `{{UBUNTU_VERSION}}` | default 22.04 |
| `{{SERVICE_NAME}}` / `{{IMAGE_NAME}}` / `{{CONTAINER_NAME}}` | project-name slug |
| `{{EXTRA_APT_PACKAGES}}` | extra apt packages |
| `{{CONDITIONAL_RENDERING_LIBS}}` | MuJoCo/robosuite → libegl, libosmesa |
| `{{THIRD_PARTY_DEPS}}` | C++ deps → `/opt/third_party/` |
| `{{EXTRA_PIP_INSTALLS}}` | flash-attn etc. |
| `{{EXTRA_ENTRYPOINT_STEPS}}` | first-run weight download, compile-on-start |

## Key Rules

- Source not baked in — mounted at `/workspace/<project>` via compose.
- flash-attn requires `--no-build-isolation` **and** CUDA `devel` base.
- C++ deps: clone to `/opt/third_party/` pinned by commit.
- entrypoint: `set -e`; end with `exec "$@"`; editable install on start.
- compose: `context: ..`; `network_mode/ipc/pid: host` for training; mount `${HOME}/.cache/huggingface`; `command: tail -f /dev/null`; ulimits `memlock: -1`.
- X11: add `/tmp/.X11-unix`, `${HOME}/.Xauthority`, `DISPLAY`.

## Common Mistakes

- **`COPY . .`** — baked source breaks editable install.
- **flash-attn w/o `--no-build-isolation`** — pulls non-CUDA wheels.
- **CUDA 12 with `cudnn8`** — use `cudnn9`.
- **Mixing conda with uv** — this subagent is uv-only.
- **Same `container_name` for headless + x11** — keep `-headless` / `-gui` suffixes.
- **Missing HF cache mount** — re-downloads every restart.

## Classification & Dispatch

After the base `docker/` is generated and imports pass, classify the repo:

| Signal | Classification | Main thread next action |
|--------|---------------|-------------|
| Step 0 lookup hit (repo is in verified registry) | **already_verified** | Print `quick_start` to user; do nothing else. |
| Imports `mujoco` / `sapien` / `mani_skill` / `libero` / `robocasa` / `robosuite` / `isaacgym` / `brax` / `mujoco-mjx` | **benchmark** | `Skill(benchmark-env-generator)` |
| Imports `openpi` / `lerobot` / `diffusion_policy` / `policy_websocket`; or has a deploy / inference / serve script wrapping a checkpoint; no sim markers | **policy** | `Skill(policy-env-generator)` |
| Imports `rospy` / `rclpy` / `franka_interface` / `pyrealsense2` | **robot** | `Skill(robot-env-generator)` (currently stub) |
| None of the above | **plain** | No further dispatch. This subagent owns the receipt step (see below). |

Write the classification to `<repo>/docker/.classification` as a single word (`benchmark` / `policy` / `robot` / `plain`) so re-runs know what happened last time.

**IMPORTANT:** Do NOT invoke another subagent. Return your classification in the JSON output and let the main thread orchestrate the next step.

## Final step: install.md + history.md (plain only)

Run this step **only when the classification is `plain`**. For `benchmark` / `policy` / `robot`, the matching sub-subagent owns receipt generation — do not render a second pair here.

Prerequisites: Build and runtime verify must have passed. Skip silently if either failed and set `errors` field accordingly in the output.

Render two markdown files at the **target repo root** (NOT under `docker/`):

- `install.md` — minimum reproducibility recipe. Template: `${CLAUDE_PLUGIN_ROOT}/shared/templates/base/install.md.template`.
- `history.md` — one-shot record of this run. Template: `${CLAUDE_PLUGIN_ROOT}/shared/templates/base/history.md.template`.

Both files are **English-only by contract** and are **regenerated on every re-run** (overwritten, not appended). Generated markdown content must not contain Chinese or any other non-English language, regardless of the user's chat-language preference.

## Receipt placeholders (final-step templates)

Inherits all placeholders above. Additions:

| Placeholder | Source |
|-------------|--------|
| `{{BUILD_TIMESTAMP}}` | `date -Iseconds` captured at start of final step |
| `{{TARGET_REPO_COMMIT}}` | `git -C <repo> rev-parse --short HEAD` |
| `{{PKG_INSTALL_STRATEGY}}` | `uv sync --frozen` / `uv pip install .` / `uv pip install -r requirements.txt` |
| `{{LOCKFILE_STATUS}}` | `uv.lock present (N packages)` or `no lockfile — pinned from requirements.txt` |
| `{{CHECK_PREREQS_RESULT}}` / `{{BUILD_RESULT}}` / `{{NVIDIA_SMI_RESULT}}` / `{{TORCH_CUDA_RESULT}}` / `{{PKG_IMPORT_RESULT}}` | `OK` or `FAIL: <error>` |
| `{{FINAL_REPORT_SUMMARY}}` | 3–6 sentence plain-English prose summary of what works, what broke, residual risk |

## Templates

All under `${CLAUDE_PLUGIN_ROOT}/shared/templates/base/`:
- `Dockerfile.template`
- `entrypoint.sh.template`
- `check_prereqs.sh.template` — host-side Docker/GPU verification
- `docker-compose.headless.yaml.template`
- `docker-compose.x11.yaml.template`
- `README.md.template`
- `install.md.template` — repo-root reproducibility recipe (plain classification)
- `history.md.template` — repo-root subagent run log (plain classification)

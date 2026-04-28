# Case Studies

Annotated diff-from-template for each of the four reference benchmarks. When generating a new benchmark's `docker/`, pick the closest match and copy its **unique** snippets.

Paths below are relative to the user's `~/repos/` layout.

## LIBERO (uv + MuJoCo + config.yaml init)

**Category**: `IL` — has `reward_shaping=True` (main criterion passes), but sparse success-based; no `<pkg>/algorithms/`, no gym registration (robosuite is single-env CPU), README focuses on VLA evaluation. Aux score ≈ 2/9 → IL.

**Source files**:
- `~/repos/LIBERO/docker/Dockerfile`
- `~/repos/LIBERO/docker/entrypoint.sh`
- `~/repos/LIBERO/docker/docker-compose.headless.yaml`
- `~/repos/LIBERO/docker/docker-compose.x11.yaml`
- `~/repos/LIBERO/docker/README.md`

**Flags**:
- `NEEDS_VULKAN=0`
- `THIRD_PARTY_SIM=0`
- `CUDA_EXT_BUILD=0`
- `CONFIG_INIT=1`
- `ASSET_BOOTSTRAP=1` (prompt only, no auto-download)
- `PYTHON_VERSION=3.8` (LIBERO-specific; others default 3.10)
- `PKG_MGR=uv`

**Unique snippets**:

- Nested-source detection in entrypoint:

```bash
if [ -f /workspace/LIBERO/setup.py ]; then
  LIBERO_ROOT="/workspace/LIBERO"
elif [ -f /workspace/setup.py ]; then
  LIBERO_ROOT="/workspace"
fi
```

- `config.yaml` init **before** editable install (otherwise `import libero` prompts interactively during `pip install -e`):

```bash
export LIBERO_CONFIG_PATH="${LIBERO_ROOT}/.libero"
mkdir -p "${LIBERO_CONFIG_PATH}"
python -c "
import os, yaml
config = {
    'benchmark_root': '${LIBERO_ROOT}/libero/libero',
    'bddl_files': '${LIBERO_ROOT}/libero/libero/bddl_files',
    'init_states': '${LIBERO_ROOT}/libero/libero/init_files',
    'datasets': '${LIBERO_ROOT}/libero/datasets',
    'assets': '${LIBERO_ROOT}/libero/libero/assets',
}
with open('${LIBERO_CONFIG_PATH}/config.yaml', 'w') as f:
    yaml.dump(config, f)
"
```

- Dataset is prompt-only (download takes tens of GB):

```bash
if [ ! -d "${LIBERO_ROOT}/libero/datasets" ]; then
  echo "[INFO] Datasets not found. Run: python benchmark_scripts/download_libero_datasets.py --use-huggingface"
fi
```

- **Smoke test** (headless, no dataset): `robosuite.make` with renderers disabled bypasses the task-suite / BDDL dataset dependency.

```python
import numpy as np
import robosuite
env = robosuite.make('Lift', has_renderer=False, has_offscreen_renderer=False,
                     use_camera_obs=False, reward_shaping=True)
env.reset()
for _ in range(10):
    env.step(np.zeros(env.action_dim))
print('smoke test OK')
```

## robocasa (uv + MuJoCo + third-party robosuite pin)

**Category**: `IL` — same reasoning as LIBERO: `reward_shaping=True` available, but no in-tree training baselines, VLA/eval-focused. Aux score ≈ 2/9 → IL.

**Source files**:
- `~/repos/robocasa/docker/Dockerfile`
- `~/repos/robocasa/docker/entrypoint.sh`

**Flags**:
- `NEEDS_VULKAN=0`
- `THIRD_PARTY_SIM=1` (robosuite v1.5.2)
- `CUDA_EXT_BUILD=0`
- `CONFIG_INIT=1` (`setup_macros.py`)
- `ASSET_BOOTSTRAP=1` (auto-download 5 GB kitchen assets)
- `PYTHON_VERSION=3.10`
- `PKG_MGR=uv`

**Unique snippets**:

- Third-party sim pinned in the Dockerfile (before the entrypoint):

```dockerfile
RUN mkdir -p /opt/third_party \
 && git clone https://github.com/ARISE-Initiative/robosuite.git /opt/third_party/robosuite \
 && cd /opt/third_party/robosuite \
 && git checkout v1.5.2 \
 && uv pip install -e .
```

- Asset presence check + force-download (robocasa tasks hard-fail without textures):

```bash
ROBOCASA_ASSETS="${ROBOCASA_ASSETS:-/workspace/robocasa/models/assets}"
if [ ! -d "${ROBOCASA_ASSETS}/textures" ] || [ -z "$(ls -A "${ROBOCASA_ASSETS}/textures" 2>/dev/null)" ]; then
  yes | python /workspace/robocasa/scripts/download_kitchen_assets.py
fi
```

- Private macros must be set up before first `robocasa` import:

```bash
if ! python -c "import robocasa.macros_private" 2>/dev/null; then
  python /workspace/robocasa/scripts/setup_macros.py
fi
```

- **Smoke test** (headless, no dataset): pick any kitchen task through `robosuite.make` — the textures are only needed at render time, so `has_offscreen_renderer=False` keeps the test asset-free. (If your installed robocasa version hard-requires textures even without offscreen, fall back to the LIBERO-style `Lift` env.)

```python
import numpy as np
import robosuite
env = robosuite.make('PnPCounterToCab', has_renderer=False, has_offscreen_renderer=False,
                     use_camera_obs=False, reward_shaping=True)
env.reset()
for _ in range(10):
    env.step(np.zeros(env.action_dim))
print('smoke test OK')
```

## ManiSkill (micromamba + Vulkan + SAPIEN physx warmup)

**Category**: `RL (sb3 mode)` — dense reward + gymnasium registration + parallel env batching + JAX/SAPIEN stateless step. No in-tree baselines (ManiSkill examples use third-party RL libs), so `train_rl_policy.py` gets the sb3 template. Aux score ≈ 5/9 → RL + `BASELINES_MODE=sb3`.

**Source files**:
- `~/repos/ManiSkill/docker/Dockerfile`
- `~/repos/ManiSkill/docker/entrypoint.sh`
- `~/repos/ManiSkill/docker/nvidia_icd.json`
- `~/repos/ManiSkill/docker/nvidia_layers.json`

**Flags**:
- `NEEDS_VULKAN=1`
- `THIRD_PARTY_SIM=0`
- `CUDA_EXT_BUILD=0`
- `CONFIG_INIT=0` (physx binary download happens via Python call)
- `ASSET_BOOTSTRAP=1` (prompt only)
- `PYTHON_VERSION=3.10`
- `PKG_MGR=mamba` (conda env name: `maniskill`)

**Unique snippets**:

- Base image is `nvidia/cudagl:11.3.1-devel-ubuntu20.04`.
- `setuptools<75` pin is **mandatory** because SAPIEN still imports `pkg_resources`:

```dockerfile
RUN micromamba run -n maniskill python -m pip install "setuptools<75"
```

- Vulkan ICD / layer files copied at fixed paths:

```dockerfile
COPY docker/nvidia_icd.json /usr/share/vulkan/icd.d/nvidia_icd.json
COPY docker/nvidia_layers.json /etc/vulkan/implicit_layer.d/nvidia_layers.json
```

- PhysX GPU binary pre-download (avoids first-run network dependency):

```dockerfile
RUN micromamba run -n maniskill python -c "import sapien.physx as physx; physx.enable_gpu()" || true
```

- Entrypoint uses `micromamba run -n maniskill` as the exec prefix:

```bash
exec micromamba run -n maniskill "$@"
```

- **Smoke test** (headless, no dataset): ManiSkill uses standard gymnasium API, so `render_mode=None` + `action_space.sample()` is the canonical shape.

```python
import numpy as np
import gymnasium as gym
import mani_skill.envs  # noqa: F401 — registers the envs
env = gym.make('PickCube-v1', render_mode=None)
env.reset(seed=0)
for _ in range(10):
    env.step(env.action_space.sample())
print('smoke test OK')
```

## RoboTwin (uv + cuda devel + CUDA ext + auto-assets)

**Category**: `IL` — primary use is IL eval (policy subdirectory + BDDL-like task specs); despite having SAPIEN env with reward, RoboTwin's training entrypoint is a third-party imitation pipeline, not an RL loop. If you want to use RoboTwin as RL (aux score could reach 4), pass `BENCHMARK_CATEGORY=RL` explicitly.

**Source files**:
- `~/repos/RoboTwin/docker/Dockerfile`
- `~/repos/RoboTwin/docker/entrypoint.sh`

**Flags**:
- `NEEDS_VULKAN=1`
- `THIRD_PARTY_SIM=0`
- `CUDA_EXT_BUILD=1` (CuRobo compiles nvidia-curobo from source)
- `CONFIG_INIT=0`
- `ASSET_BOOTSTRAP=1` (auto-download via `ROBO_AUTO_ASSETS=1`, default on)
- `PYTHON_VERSION=3.10`
- `PKG_MGR=uv`

**Unique snippets**:

- `devel` base image + `TORCH_CUDA_ARCH_LIST`:

```dockerfile
FROM nvidia/cuda:12.1.1-cudnn8-devel-ubuntu22.04
ENV TORCH_CUDA_ARCH_LIST="7.0;7.5;8.0;8.6;8.9;9.0+PTX"
ENV CUDA_HOME=/usr/local/cuda
```

- `git-lfs` for CuRobo assets + `uv sync` includes source build:

```dockerfile
RUN git lfs install && uv sync --frozen
```

- Auto-download gated by env flag:

```bash
ROBO_AUTO_ASSETS="${ROBO_AUTO_ASSETS:-1}"
if [ "$ROBO_AUTO_ASSETS" = "1" ] && [ -d "$RT_ROOT" ]; then
  if ... assets missing ...; then
    (cd "$RT_ROOT" && bash script/_download_assets.sh)
  fi
fi
```

- **Smoke test** (headless, no policy, no dataset): plain env constructor with rendering disabled.

```python
import numpy as np
from envs.block_hammer_beat import block_hammer_beat  # adjust import to the target task module
env = block_hammer_beat(render_freq=0)   # or equivalent flag that disables rendering
env.reset()
for _ in range(10):
    env.step(env.action_space.sample())
print('smoke test OK')
```

## loco-mujoco (uv + MuJoCo + JAX/MJX, no policy-server)

**Category**: `RL (dispatcher mode)` — prototypical RL benchmark:
- main passes: `LocomotionReward` class with 7 weighted terms, `reward_type` in conf.yaml
- aux score ≈ 8/9: gym-like `RLFactory.make`, `VecEnv`, `horizon: 1000`, JAX stateless MJX step, low-dim obs, in-tree `loco_mujoco/algorithms/{ppo,gail,amp}_jax.py`, README "imitation learning benchmark for locomotion", shaped multi-term reward
- `BASELINES_MODE=dispatcher` because `<pkg>/algorithms/` is populated and `examples/training_examples/*/experiment.py` exists

**Source files**:
- `~/repos/loco-mujoco/docker/Dockerfile`
- `~/repos/loco-mujoco/docker/entrypoint.sh`

**Flags**:
- `NEEDS_VULKAN=0`
- `THIRD_PARTY_SIM=0`
- `CUDA_EXT_BUILD=0`
- `CONFIG_INIT=0` (package self-writes `LOCOMUJOCO_VARIABLES.yaml` on first import — no interactive prompt)
- `ASSET_BOOTSTRAP=1` (HuggingFace lazy-download on `ImitationFactory.make(...)`; entrypoint only prints a hint)
- `PYTHON_VERSION=3.10`
- `PKG_MGR=uv`

**Edge case**: loco-mujoco is a sim+training library, **not** a policy-server benchmark — no `scripts/run_eval.py --policy_server_addr`. Skill sits at the boundary of "When to Use"; the fix is: still use the benchmark template, but replace the policy-server README section with training-example invocations.

**Unique snippets**:

- JAX CUDA12 post-install layer (core dep is the CPU-default `jax`):

```dockerfile
RUN uv pip install "jax[cuda12]"
```

- Opt-in MyoSkeleton license init (interactive when manual; `yes |` + env var gate when automated):

```bash
if [ "${LOCO_AUTO_MYO:-0}" = "1" ]; then
  yes | loco-mujoco-myomodel-init || true
fi
```

- HuggingFace cache bind-mounted to repo root so restarts don't re-download:

```yaml
volumes:
  - ../:/workspace
  - ../.hf_cache:/root/.cache/huggingface
environment:
  - HF_HOME=/root/.cache/huggingface
```

- **Smoke test** (headless, no dataset, no MyoSkeleton): use `RLFactory` (pure RL; does not touch datasets), **not** `ImitationFactory`:

```python
import numpy as np
from loco_mujoco import RLFactory
env = RLFactory.make('UnitreeH1')
env.reset()
for _ in range(10):
    env.step(np.random.randn(env.info.action_space.shape[0]))
print('smoke test OK')
```

Validation source: `tests/test_task_factories.py:55-57` (`test_RLFactory_numpy`) uses the same pattern.

**Anti-pattern (observed)**: picking `examples/tutorials/01_creating_mujoco_env.py` as the smoke test fails all 5 contract criteria — it uses `ImitationFactory("MyoSkeleton", task="stepinplace1")` (requires license-gated model + HF download), calls `env.render()` (needs X11), and runs `while True` (no termination). Reject tutorials whose first 15 lines contain `render()` or `while True`.

## DexterousHands (IsaacGym — uv venv + sibling isaacgym mount + setup.sh)

**Category**: `RL` (dispatcher — benchmark ships its own `bidexhands/algorithms/` with PPO/TRPO/SAC/HAPPO). Reward functions explicit in every task, reward in `step()` return, massively parallel GPU envs.

**Source files**:
- `~/repos/DexterousHands/docker/Dockerfile`
- `~/repos/DexterousHands/docker/entrypoint.sh`
- `~/repos/DexterousHands/docker/docker-compose.{headless,x11}.yaml`
- `~/repos/DexterousHands/docker/setup.sh`
- `~/repos/DexterousHands/docker/smoke_test.sh`
- `~/repos/DexterousHands/docker/README.md`

**Flags**:
- `IS_ISAACGYM=1` (key distinguishing flag)
- `NO_UV_LOCK=1` (repo has `setup.py` + `requirements.txt`, no uv.lock)
- `PYTHON_VERSION=3.8` (IsaacGym `gym_38.so` is the latest binding)
- `NEEDS_VULKAN=0`, `CUDA_EXT_BUILD=0`, `THIRD_PARTY_SIM=0`, `CONFIG_INIT=0`, `ASSET_BOOTSTRAP=0`
- `BENCHMARK_CATEGORY=RL`, `BASELINES_MODE=dispatcher`
- `BASE_IMAGE=nvidia/cuda:11.8.0-cudnn8-runtime-ubuntu20.04`
- `ISAACGYM_COMMUNITY_IMAGE=uvarc/isaacgym:1.0.preview4-cuda11`

**Key distinguishing decisions (vs MuJoCo/robosuite benchmarks)**:

- **Two-mount pattern**: keep the env-generator base mount `../:/workspace/DexterousHands` (or its template form `..:/workspace/<project>`); **add** `../../isaacgym:/workspace/isaacgym` at the `EXTENSION_VOLUME_INSERT_ABOVE` marker. Container then sees `/workspace/DexterousHands/` and `/workspace/isaacgym/` via two named mounts — clearer than mixing both into one parent-dir mount. IsaacGym source is a sibling of the repo on the host (not shipped with the benchmark, not downloadable from PyPI).
- **Auto-extract `setup.sh`**: renders from `templates/setup.sh.template`. Step 1 probes `../isaacgym/python/setup.py`; if missing, `docker pull uvarc/isaacgym:1.0.preview4-cuda11` + `docker create` + `docker cp /opt/isaacgym` + `docker rm`. Idempotent: skips pull on subsequent runs.
- **Entrypoint installs isaacgym before the benchmark**: `uv pip install -e /workspace/isaacgym/python` precedes `uv pip install -e /workspace/DexterousHands`.
- **Explicit numpy pin at build time**: `RUN uv pip install "numpy==1.23.0"` after `requirements.txt`. Without this, uv resolves numpy 1.24+ from the (un-pinned) requirements.txt, then entrypoint-time `uv pip install -e .` resolves setup.py's `numpy==1.23.0` and downgrades — burning a full install cycle and misleading smoke test runs while install is in progress.
- **Sentinel file `/tmp/entrypoint_done`**: entrypoint `rm -f`s it at start and `touch`es it at end. `setup.sh` polls via `docker exec test -f`. Avoids race on `docker stop` + `docker start` restarts.
- **No `run_demo.py` / `run_eval.py` / `train_rl_policy.py` generated**: IsaacGym env construction requires `import isaacgym` before `import torch` and a specific argparse pattern; the benchmark's native `bidexhands/train.py` handles all of this. Generated generic-RL scripts would not work.

**Unique snippets**:

- IsaacGym editable-install probe in entrypoint (runs before the benchmark itself):

```bash
ISAACGYM_PY="/workspace/isaacgym/python"
if [ -f "${ISAACGYM_PY}/setup.py" ]; then
  uv pip install -e "${ISAACGYM_PY}"
else
  echo "[WARN] IsaacGym not found. Run: bash docker/setup.sh"
fi
```

- Community-image extraction in setup.sh (idempotent):

```bash
if [ -f "${ISAACGYM_DIR}/python/setup.py" ]; then
  echo "IsaacGym already present"
else
  docker pull uvarc/isaacgym:1.0.preview4-cuda11
  CID=$(docker create uvarc/isaacgym:1.0.preview4-cuda11 dummy)
  docker cp "${CID}:/opt/isaacgym" "${ISAACGYM_DIR}"
  docker rm "${CID}"
fi
```

- **Smoke test** (L3_RL, 1-iteration training): IsaacGym `train.py` often segfaults at `gym.destroy()` (known upstream). Grep for successful iteration in log rather than trusting exit code:

```bash
(cd /workspace/DexterousHands/bidexhands && python train.py \
    --task ShadowHandOver --algo ppo --num_envs 16 --headless --max_iterations 1) \
    > /tmp/train_smoke.log 2>&1 || true
if grep -q "Learning iteration 0/1" /tmp/train_smoke.log; then
  echo "L3_RL OK"
fi
```

**Observed gotchas**:

- Skipping the numpy pin → builds appear fine but entrypoint re-runs `pip install` and downgrades numpy on every container restart; smoke test sampled mid-downgrade sees `numpy==1.24.4`.
- Forgetting to add the second `../../isaacgym:/workspace/isaacgym` mount (keeping only the base `../:/workspace/<project>`) → container can't see IsaacGym source; entrypoint's probe on `/workspace/isaacgym/python/setup.py` fails, warning branch fires, `import isaacgym` fails at runtime. **Do not** "fix" this by collapsing to a parent-dir mount `../../:/workspace`; add the sibling mount as a separate line instead.
- Installing IsaacGym raises torch to 2.4.1+cu121 (IsaacGym requires `torch>=1.8.0`, uv picks latest). Training still works; do NOT try to downgrade torch back — gymtorch CUDA extension is compiled against the current torch.
- Docker `container_name` collision when stopping and re-running: fixed `dexterousnhands_container` forces `docker compose down` before `docker compose up -d` on a re-run when config changed.

**Validation**: Smoke test 10/10 PASS on RTX 4090 + driver 570.211.01 + CUDA 12.8 host. End-to-end `bash docker/setup.sh` including cold-start (no-cache build, fresh isaacgym extraction) reproducible.

## Picking the closest template

| Target benchmark signature | Use as starting point |
|----------------------------|-----------------------|
| MuJoCo only, first-run config prompt | LIBERO |
| MuJoCo + third-party robosuite pin or large asset download | robocasa |
| SAPIEN / Vulkan, no CUDA ext build | ManiSkill |
| SAPIEN + CuRobo / flash-attn / other CUDA ext | RoboTwin |
| MuJoCo + JAX/MJX, training-style (no policy-server) | loco-mujoco |
| **IsaacGym + sibling source mount** | **DexterousHands** |

For a new benchmark that mixes signatures (e.g. SAPIEN + third-party sim pin), start from **ManiSkill** and graft the `THIRD_PARTY_SIM` block from robocasa. For a benchmark with sim but no policy-server client (training/imitation-learning library), start from **loco-mujoco** and skip the `run_eval.py --policy_server_addr` section of the README. For an **IsaacGym benchmark** (any `isaacgym` import), start from **DexterousHands** — the `IS_ISAACGYM=1` flag flips all the right conditionals (Python 3.8, second-mount insertion for `../../isaacgym:/workspace/isaacgym`, `setup.sh` generation, skip run_*.py/train_*.py).

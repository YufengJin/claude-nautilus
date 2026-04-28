# IL vs RL Classification Guide

The skill splits benchmarks into two categories based on whether the environment itself defines a reward / return signal. Category decides which scripts get generated.

## Classifier: main + 8 auxiliary signals

**Main criterion** (must pass to enter the RL candidate pool): the env defines a reward / return signal.

Probe commands (run from repo root, substitute `<pkg>` with the benchmark's Python package name):

```bash
# A. env.step returns reward (gym 4-tuple or gymnasium 5-tuple)
grep -rE 'def step\(self' <pkg>/ --include='*.py' -A 20 \
  | grep -E 'return.*reward|obs.*reward.*done|reward.*terminat' | head -5

# B. compute_reward method / Reward class hierarchy / reward_fn attribute
grep -rE 'def compute_reward|def _reward|class .*Reward\b|reward_fn\s*=' <pkg>/ --include='*.py' | head -10

# C. Reward configured through yaml / dataclass keys
grep -rE '^\s*reward_(type|params|weights|coef|scale)|^\s*reward:' --include='*.yaml' --include='*.py' | head -10
```

Any of A/B/C hitting → main criterion passes.

**8 auxiliary RL-readiness signals** (after main passes; count the hits):

| # | Signal | Probe | Weight |
|---|--------|-------|--------|
| 1 | gym / gymnasium registration | `grep -rE 'gym\.register\(|envs\.register\(' <pkg>/` | 1 |
| 2 | Vectorized env wrapper | `grep -rE 'VecEnv\|AsyncVectorEnv\|num_envs\s*[:=]'` | 1 |
| 3 | Horizon / max_episode_steps | `grep -rE 'max_episode_steps\|horizon\s*[:=]'` | 1 |
| 4 | JAX stateless step (MJX/Brax/PureJaxRL pattern) | `grep -rE 'jax\.jit\|@jax\.jit\|def step\(state, action' <pkg>/` | 1 |
| 5 | Low-dim continuous obs (not pure pixels) | Inspect `observation_space` ; `Box(shape=(n,))` for small `n` | 1 |
| 6 | In-tree algorithm baselines | `ls <pkg>/algorithms/*.py <pkg>/baselines/*.py <pkg>/agents/*.py` 2>/dev/null (exclude `__init__`) | 2 |
| 7 | README RL keywords | `grep -iE 'reinforcement learning\|policy gradient\|sample efficiency\|reward shaping' README.md` | 1 |
| 8 | Dense shaped reward (multi-term weighted vs boolean success) | Inspect reward class / config for multiple weighted terms | 1 |

Total possible score: 9. Threshold:

| Score | Category |
|-------|----------|
| main ✗ | **IL** — env has no reward concept |
| main ✓, score < 4 | **IL** — has reward but not RL-intended (e.g. LIBERO's sparse success bool) |
| main ✓, score ≥ 4 | **RL** |
| main ✓, score == 4 | **Boundary** — ask user to confirm |

## Category-specific outputs

| Category | `run_demo.py` | `run_eval.py` | `train_rl_policy.py` | extra apt/pip |
|----------|---------------|---------------|----------------------|---------------|
| **IL** | ✅ plain env rollout, X11-ready | ✅ WebSocket policy client | ❌ | — |
| **RL, has baselines** | ✅ | ✅ checkpoint-based | ✅ **dispatcher** → subprocess `examples/training_examples/<algo>/experiment.py` | — |
| **RL, no baselines** | ✅ | ✅ checkpoint-based | ✅ **sb3** template: `from stable_baselines3 import PPO, SAC, ...; model.learn(...)` | `stable-baselines3` in Dockerfile |

`train_rl_policy.py` is always named the same, regardless of dispatcher vs sb3. User-facing CLI is identical: `python scripts/train_rl_policy.py --algo ppo ...`.

## Sub-decision: baselines detection

After classifying as RL, decide dispatcher vs sb3:

```bash
HAS_BASELINES_DIR=$(ls <pkg>/algorithms/*.py 2>/dev/null | grep -v __init__ | head -1)
HAS_TRAIN_EXAMPLES=$(find examples/training_examples examples/train -maxdepth 3 -name 'experiment.py' 2>/dev/null | head -1)
```

- Either hit → **dispatcher mode**. Build `ALGO_MAP` from `<pkg>/algorithms/` filenames (`ppo_jax.py` → `ppo`, `gail_jax.py` → `gail`, `sac.py` → `sac`) mapped to `examples/training_examples/<algo>/experiment.py` if the matching example dir exists; else to a placeholder with a clear error.
- Neither hit → **sb3 mode**. Populate `ALGO_MAP` with sb3 classes: `{'ppo': PPO, 'sac': SAC, 'td3': TD3, 'ddpg': DDPG, 'dqn': DQN, 'a2c': A2C}`. Add `RUN uv pip install "stable-baselines3[extra]"` to the Dockerfile (conditional `{{#NEEDS_SB3}}` block).

## Config: Hydra + `conf/`

Each `--algo` has one yaml in `conf/`:

```
docker/
  scripts/
    train_rl_policy.py
    conf/
      ppo.yaml
      sac.yaml
      td3.yaml
```

Dispatcher mode: copy the upstream repo's existing conf (e.g. loco-mujoco's `examples/training_examples/jax_rl/conf.yaml`) into `conf/ppo.yaml` verbatim + one header comment. sb3 mode: use the defaults below.

### sb3 default yamls (shipped with skill)

`conf/ppo.yaml`:

```yaml
# @package _global_
algo: ppo
env_id: {{SMOKE_ENV_ID}}
total_timesteps: 1_000_000
n_envs: 8
n_steps: 2048
batch_size: 64
n_epochs: 10
gamma: 0.99
gae_lambda: 0.95
clip_range: 0.2
ent_coef: 0.0
vf_coef: 0.5
max_grad_norm: 0.5
learning_rate: 3e-4
policy: MlpPolicy
policy_kwargs:
  net_arch: [256, 256]
checkpoint_dir: /workspace/.sb3_checkpoints/${algo}
wandb: null
```

`conf/sac.yaml` / `conf/td3.yaml` / `conf/ddpg.yaml` / `conf/dqn.yaml` / `conf/a2c.yaml` follow the same shape. These are **safe defaults**, not tuned. Users override with Hydra: `python train_rl_policy.py --algo ppo total_timesteps=5000`.

## Known edge cases

1. **LIBERO** has `reward_shaping=True` → main passes. But it ships no `<pkg>/algorithms/`, has no `vmap`/`VecEnv` (robosuite is single-env CPU by design), README is VLA-focused. Auxiliary score ≈ 2–3 → **IL**.
2. **loco-mujoco** has `LocomotionReward` class with multi-term weighted reward → main passes. Ships `loco_mujoco/algorithms/` (PPO/GAIL/AMP) + `examples/training_examples/` + MJX vmap-able steps + README mentions "imitation learning benchmark for locomotion". Auxiliary score ≥ 7 → **RL**.
3. **ManiSkill** has env-level dense reward + gymnasium registration + `ManiSkill.envs` parallel batching + no own algorithms directory (the `ManiSkill.examples` uses third-party RL libs). Main ✓, aux score ≈ 5 (signals 1/2/3/4/7/8 hit, 6 miss) → **RL without baselines** → sb3 mode.
4. **RoboTwin** is IL+RL hybrid: ships imitation-learning eval entry but also has a training example under `policy/`. Depends on which sub-tree the skill is aimed at; may need user hint.
5. **Pure VLA benchmarks without reward** (e.g. some language-conditioned robot manipulation suites): main fails → **IL**, skip L2 assertion (or downgrade to warning if env.step returns a tuple without reward field — record `reward_probe: none` in DOCUMENTATION).

## Override

Users can force a category with an env var at generation time:

```bash
BENCHMARK_CATEGORY=IL  # or RL, bypasses classifier
```

Skill should honor this and record `category_override: IL (forced)` in `history.md`.

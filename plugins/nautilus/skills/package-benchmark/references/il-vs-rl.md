# Deciding IL or RL

Read this at step 2, before generating anything. The verdict decides which entry point the
benchmark gets, and a wrong verdict produces scripts that run and measure the wrong thing.

The question is **not** "could you do RL on this?" — you can do RL on anything with a reward.
It is "does this repo define a reward it intends to be trained on?" A benchmark whose reward
is a success boolean the authors added so evaluation has a number is an IL benchmark.

## Main criterion

The environment defines a reward or return signal. Any one of these hits is enough:

```bash
# A. step() returns a reward, in the gym 4-tuple or gymnasium 5-tuple
grep -rE 'def step\(self' <pkg>/ --include='*.py' -A 20 \
  | grep -E 'return.*reward|obs.*reward.*done|reward.*terminat' | head -5

# B. a reward function, class or attribute
grep -rE 'def compute_reward|def _reward|class .*Reward\b|reward_fn\s*=' <pkg>/ --include='*.py' | head

# C. reward configured through yaml or a dataclass
grep -rE '^\s*reward_(type|params|weights|coef|scale)|^\s*reward:' -r --include='*.yaml' --include='*.py' | head
```

Main criterion fails ⇒ **IL**, and stop here.

## Auxiliary signals

Main criterion passes: count these. They separate "has a reward" from "is built for training
against that reward".

| # | Signal | Probe | Weight |
|---|---|---|---|
| 1 | gym / gymnasium registration | `grep -rE 'gym\.register\(\|envs\.register\(' <pkg>/` | 1 |
| 2 | Vectorised env wrapper | `grep -rE 'VecEnv\|AsyncVectorEnv\|num_envs\s*[:=]' <pkg>/` | 1 |
| 3 | Horizon / max episode steps | `grep -rE 'max_episode_steps\|horizon\s*[:=]' <pkg>/` | 1 |
| 4 | Stateless JAX step (MJX, Brax) | `grep -rE 'jax\.jit\|def step\(state, action' <pkg>/` | 1 |
| 5 | Low-dimensional continuous obs, not pure pixels | inspect `observation_space` | 1 |
| 6 | **In-tree algorithm baselines** | `ls <pkg>/{algorithms,baselines,agents}/*.py` excluding `__init__` | **2** |
| 7 | README uses RL vocabulary | `grep -iE 'reinforcement learning\|policy gradient\|reward shaping\|sample efficiency' README.md` | 1 |
| 8 | Dense shaped reward: several weighted terms, not a boolean | inspect the reward class or config | 1 |

Maximum 9.

| Outcome | Verdict |
|---|---|
| main fails | **IL** |
| main passes, score < 4 | **IL** — has a reward, is not built around it |
| main passes, score == 4 | **boundary** — ask the user before generating |
| main passes, score > 4 | **RL** |

Signal 6 is weighted 2 because shipping trained baselines is the strongest statement a repo
can make about its intent, and because it also decides the RL sub-mode below.

## RL sub-decision

```bash
ls <pkg>/algorithms/*.py 2>/dev/null | grep -v __init__ | head -1
find examples/training_examples examples/train -maxdepth 3 -name 'experiment.py' 2>/dev/null | head -1
```

Either hits ⇒ **dispatcher mode**: the generated trainer shells out to the repo's own
training entry points, and the algorithm map is built from those filenames.
Neither ⇒ **sb3 mode**: the generated trainer uses `stable-baselines3`.

`isaacgym` anywhere in the dependencies ⇒ RL, dispatcher mode, and the short-circuit in
`rl-benchmarks.md` applies before anything else.

## Verdicts worth knowing

These five are where a first-principles reading of the probes gets the answer wrong.

| Benchmark | Verdict | Why it is not the obvious answer |
|---|---|---|
| **LIBERO** | IL (score ≈ 2) | `reward_shaping=True` exists and the main criterion passes, but the reward is a success boolean, robosuite is single-env CPU by design, there are no in-tree baselines, and the README is entirely about VLA evaluation. |
| **RoboCasa** | IL (score ≈ 2) | Same shape as LIBERO. Large asset download, no training tooling. |
| **ManiSkill** | RL, **sb3** (score ≈ 5) | Dense reward, gymnasium registration, GPU-parallel envs — but its examples import third-party RL libraries rather than shipping baselines, so signal 6 misses and dispatcher mode has nothing to dispatch to. |
| **RoboTwin** | IL, sometimes RL | SAPIEN env with a reward, but the shipped training entry point is a third-party imitation pipeline. Aux score can reach 4. This is the boundary case: ask. |
| **loco-mujoco** | RL, **dispatcher** (score ≈ 8) | Multi-term weighted `LocomotionReward`, MJX vmap-able steps, in-tree PPO/GAIL/AMP, `examples/training_examples/*/experiment.py`. Note it is *not* a policy-server benchmark: it has no eval-against-a-server story, so the IL client does not apply. |

## Overriding the classifier

The user may know better. `BENCHMARK_CATEGORY=IL` or `=RL` in the environment forces the
verdict; record it in `history.md` as `category: RL (forced by user)` alongside the probe
evidence that was overridden. An override that is not written down is indistinguishable from
a misclassification six months later.

## What to record

`history.md` needs the main criterion's hit or miss with the file and line that decided it,
the eight-row auxiliary table with evidence per row, the total, and the verdict. A verdict
with no evidence cannot be checked, and the one thing that reliably catches a
misclassification is L2: if the verdict is RL and `step` returns no finite reward, the
classifier was wrong.

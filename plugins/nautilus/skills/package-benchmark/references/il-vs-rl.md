# Deciding IL or RL

Read this at step 2, before generating anything. The verdict decides which entry point the
benchmark gets; scripts built on a wrong one run and measure the wrong thing.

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

Maximum 9. Cite a file and line for each signal that scores, and the empty probe for each that
does not. A probe hit is a candidate; score it on what the code does:

- **6** counts RL algorithms implemented in this repo. An example that imports a third-party RL
  library does not count, nor does an imitation-learning pipeline.
- **8** needs the list of weighted terms in the reward `step` returns as the repo configures it.
  An option that could shape the reward does not count.

| Outcome | Verdict |
|---|---|
| main fails | **IL** |
| main passes, score < 4 | **IL** |
| main passes, score == 4, or a signal that can be read either way decides the verdict | **boundary** — ask the user before generating, and record the answer as an override |
| main passes, score > 4 | **RL** |

Signal 6 is weighted 2 because shipping baselines is the strongest statement of intent a repo
can make.

## RL sub-decision

```bash
ls <pkg>/algorithms/*.py 2>/dev/null | grep -v __init__ | head -1
find examples/training_examples examples/train -maxdepth 3 -name 'experiment.py' 2>/dev/null | head -1
```

Either finds an RL training entry point in this repo ⇒ **dispatcher mode**: the generated
trainer shells out to the repo's own training entry points, and the algorithm map is built
from those filenames.
Neither ⇒ **sb3 mode**: the generated trainer uses `stable-baselines3`.

`isaacgym` anywhere in the dependencies ⇒ RL, dispatcher mode, and the short-circuit in
`rl-benchmarks.md` applies before anything else.

## Overriding the classifier

The user may know better. `BENCHMARK_CATEGORY=IL` or `=RL` in the environment forces the
verdict; record it in `history.md` as `category: RL (forced by user)` alongside the probe
evidence that was overridden, so it can be told from a misclassification.

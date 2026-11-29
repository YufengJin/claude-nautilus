# RL benchmarks

Read this when step 2 returns RL. An RL benchmark has no policy server and no eval client:
its policy is a checkpoint the training script produces, so the deliverables are a trainer, a
checkpoint-based eval, and the same spec and receipts as any other benchmark.

## IsaacGym short-circuits first

Any `isaacgym` import anywhere in the dependencies, and almost none of this skill applies:

- Generate **no** trainer and **no** eval script. IsaacGym requires `import isaacgym` strictly
  before `import torch`, plus its own argparse conventions; the benchmark's native
  `train.py` already handles both and a generated generic trainer cannot.
- Skip the spec capture. The obs/action contract only exists to bind a policy server, and
  there is none.
- The smoke test is the benchmark's own trainer for one iteration. `gym.destroy()` segfaults
  at exit on most IsaacGym versions, so **grep the log for progress rather than trusting the
  exit code**:

  ```bash
  (cd <pkg> && python train.py --task <Task> --algo ppo --num_envs 16 --headless --max_iterations 1) \
      > /tmp/train_smoke.log 2>&1 || true
  grep -q "Learning iteration 0/1" /tmp/train_smoke.log && echo "L3_RL OK"
  ```

- Still write both receipts. `history.md` records that the short-circuit fired and why.

Everything else IsaacGym needs — the sibling `isaacgym` source mount, Python 3.8, the numpy
pin — belongs to `dockerize-repo` and is already done by the time this skill runs.

## Trainer: dispatcher or sb3

The sub-decision comes from `il-vs-rl.md`.

**Dispatcher mode** — the repo ships its own baselines. The generated
`scripts/train_rl_policy.py` builds an algorithm map from `<pkg>/algorithms/*.py` filenames
(`ppo_jax.py` → `ppo`) to the matching `examples/training_examples/<algo>/experiment.py`, and
shells out. Copy the repo's own config for each algorithm rather than writing one: upstream's
hyperparameters are the ones its published numbers came from. An algorithm with no matching
example gets a map entry that fails with a message naming the missing path, not a silent
fallback to a different algorithm.

**sb3 mode** — no in-tree baselines. The trainer wraps `stable-baselines3`, and the shipped
configs under `${CLAUDE_PLUGIN_ROOT}/skills/package-benchmark/assets/rl/conf/` (rendered to
`scripts/conf/`) are safe defaults, not tuned ones. Say so in `benchmark.md`: a reader who
assumes these reproduce a paper will spend a week finding out otherwise. The trainer imports
`utils/data_logger.py`; render it with
`python3 "${CLAUDE_PLUGIN_ROOT}/lib/data-logger/render_data_logger.py" --backend both
--features scalar,text --output <repo>/utils/data_logger.py`.

Either way the user-facing command is the same:

```bash
python scripts/train_rl_policy.py --algo ppo total_timesteps=1000000
```

Templates live in `${CLAUDE_PLUGIN_ROOT}/skills/package-benchmark/assets/rl/`
(`train_rl_policy.py.dispatcher.template`, `train_rl_policy_sb3.py.template`,
`conf/*.yaml.template`); either renders to `scripts/train_rl_policy.py`. Check every path a
rendered trainer references against the repo in front of you.

## L3_RL

```bash
docker compose -p <slug> -f docker/docker-compose.headless.yaml exec -T <service> \
    python scripts/train_rl_policy.py --algo <first> total_timesteps=5000 wandb=null
```

Keep the environment count small — several JAX backends allocate per-environment buffers
eagerly, and a replay buffer sized for a real run will OOM a smoke test.

**L3_RL failure is a warning, not a blocker.** It means the training code has a bug; the image
is still a working benchmark. Record the failure and its last lines in `history.md` and ship.
This is the opposite of L3 for IL, where a failure means evaluation is broken and nothing
downstream can use the image.

## Evaluating an RL benchmark

`scripts/run_eval.py` for RL loads a checkpoint and rolls it out; it does not connect to
anything. Render it from
`${CLAUDE_PLUGIN_ROOT}/skills/package-benchmark/assets/rl/run_eval.py.rl.template` and fill
its three REQUIRED slots and its `{{…}}` placeholders — the flags, the run directory, the results file and the log lines
are the same contract as the IL script, and are not yours to reinvent. Report mean return
and, if the environment has one, success rate — and report whichever the benchmark's own
papers report, so the numbers are comparable. Do not substitute one for the other because it
is easier to compute.

## The spec, for RL

Still capture and validate it. `images` may be empty for a state-only locomotion benchmark;
`state` and `action` are not, and the action `layout`, `units` and bounds are exactly what a
reader needs to know whether a checkpoint from elsewhere could ever be run here. Set
`captured_from.category` to `RL`.

# RL benchmarks

Read this when step 2 returns RL. An RL benchmark has no policy server and no eval client:
its policy is a checkpoint the training script produces, so the deliverables are a trainer, a
checkpoint-based eval, and the same spec and receipts as any other benchmark.

## IsaacGym short-circuits first

Any `isaacgym` import anywhere in the dependencies, and almost none of this skill applies:

- Generate **no** trainer and **no** eval script: the benchmark's own training script is the
  entry point.
- Skip the spec capture. The obs/action contract only exists to bind a policy server, and
  there is none.
- The only tier is L3_RL: the benchmark's own trainer, headless, with few environments, for
  one iteration, its output saved to a log. It passes when the log holds the line the trainer
  prints for that iteration after its update; cite the code that updates and then prints it.
  Record the exit code too; it does not decide this tier.
- Write both receipts. `history.md` records that the short-circuit fired and why. Of the
  skill's acceptance checks, *Verdict*, *Smoke* and *Receipts* apply.

## Trainer: dispatcher or sb3

The sub-decision comes from `il-vs-rl.md`.

**Dispatcher mode** — the repo ships its own baselines. The generated
`scripts/train_rl_policy.py` builds an algorithm map from `<pkg>/algorithms/*.py` filenames
(`ppo_jax.py` → `ppo`) to the matching `examples/training_examples/<algo>/experiment.py`, and
shells out. Copy the repo's own config for each algorithm rather than writing one, so a run
uses the hyperparameters behind upstream's published numbers. An algorithm with no matching
example gets a map entry that fails with a message naming the missing path, not a silent
fallback to a different algorithm.

**sb3 mode** — no in-tree baselines. The trainer wraps `stable-baselines3`, and the shipped
configs under `${CLAUDE_PLUGIN_ROOT}/skills/package-benchmark/assets/rl/conf/` (rendered to
`scripts/conf/`) are defaults, not tuned to reproduce a paper; `benchmark.md` says so. The
trainer imports `utils/data_logger.py`; render it with
`python3 "${CLAUDE_PLUGIN_ROOT}/lib/data-logger/render_data_logger.py" --backend both
--features scalar,text --output <repo>/utils/data_logger.py`. `env_id` is a task id from the
spec, and the trainer's one slot, `make_env(env_id, seed)`, builds that task. The checkpoint
keeps the run's whole config as `train_config`, so an environment setting you add goes in
`scripts/conf/` too. Deliver the algorithms the user named, else every shipped config; leave
one out only when its class rejects the benchmark's action space, and quote that error in
`history.md`.

Either way the algorithm is chosen with `--algo` and the remaining arguments are Hydra
overrides. Their names come from `scripts/conf/` in sb3 mode, as below, and from the repo's own
entry point in dispatcher mode:

```bash
python scripts/train_rl_policy.py --algo ppo total_timesteps=1000000
```

Templates live in `${CLAUDE_PLUGIN_ROOT}/skills/package-benchmark/assets/rl/`
(`train_rl_policy.py.dispatcher.template`, `train_rl_policy_sb3.py.template`,
`conf/*.yaml.template`); either renders to `scripts/train_rl_policy.py`. Check every path a
rendered trainer references against the repo in front of you.

## The task and the workers

Both checks look at the environments themselves:

- **Task:** for each of two task ids (or the only one), `make_env` in the trainer and in
  `run_eval.py` returns an environment whose own class or attribute identifies it as that
  task; cite the code that sets it. Both raise for an id that is not a task. In dispatcher
  mode, the environment that the entry point builds under its config for each id stands in
  for the trainer's `make_env`, and only `run_eval.py` has to raise.
- **Workers (sb3 mode):** the two workers of `build_vec_env(<task>, 0, 2)`, given the same
  actions for at least four episodes, return different observation or reward sequences, with
  the first episode left out too. It is "not applicable" only when the benchmark's reset and
  step draw no random numbers. Record that with the code cited and with equal sequences from
  `build_vec_env(<task>, 0, 1)` and `build_vec_env(<task>, 1, 1)`. In dispatcher mode the
  workers are the repo's own, so record "not applicable" and cite where its entry point
  builds them.

## L3_RL

Run this for every delivered algorithm: each config in `scripts/conf/` in sb3 mode, and each
`--list-algos` entry whose entry point exists in dispatcher mode. For any other entry, record
the message it fails with.

```bash
docker compose -p <slug> -f docker/docker-compose.headless.yaml exec -T <service> \
    python scripts/train_rl_policy.py --algo <algo> env_id=<task> total_timesteps=5000 \
    wandb=null checkpoint_dir=/tmp/smoke/ckpt +log_dir=/tmp/smoke/log \
    hydra.run.dir=/tmp/smoke/hydra
```

`<task>` is not the config's default unless it is the only task. Where the config has
`learning_starts`, add `learning_starts=1000`, so the run reaches its updates. In dispatcher
mode use the entry point's own names for the overrides, and a run that includes an update.

An algorithm passes when the command exits 0, the run wrote a new checkpoint, and the run
shows at least one optimizer update:

- sb3 mode: the trainer prints `[train] updates=<n> weights_changed=True` with `n` of at
  least 1. It exits non-zero otherwise.
- Dispatcher mode: the repo's trainer recorded at least one update in the checkpoint or that
  run's log (cite the code that counts it; environment steps are not updates), or the saved
  weights, target networks left out, differ from the ones that run started with. With
  neither, the algorithm fails.

L3_RL passes when at least one algorithm is delivered and every one passes. Record each
separately, and keep its checkpoint until the checks below have used it.

**L3_RL failure is a warning, not a blocker**: the image is still a working benchmark. Record
the failure and its last lines in `history.md` and ship. This is the opposite of L3 for IL,
where nothing downstream can use the image.

## Evaluating an RL benchmark

`scripts/run_eval.py` for RL loads a checkpoint and rolls it out; it does not connect to
anything. Render it from
`${CLAUDE_PLUGIN_ROOT}/skills/package-benchmark/assets/rl/run_eval.py.rl.template` and fill
its four REQUIRED slots and its `{{…}}` placeholders — the flags, the run directory, the
results file and the log lines are the same contract as the IL script, and are not yours to
reinvent. Report mean return and, if the environment has one, success rate — and report
whichever the benchmark's own papers report, so the numbers are comparable. Never substitute
one for the other.

Acceptance, after L3_RL, for each algorithm that passed it and with the checkpoint that run
wrote. For any other algorithm, record these as not run; that blocks nothing:

- `run_eval.py --checkpoint <path> --algo <algo> --task <task> --episodes 1
  --log-dir /tmp/smoke` exits 0, with L3_RL's `<task>`. The `results.json` it names has that
  path as `checkpoint`, that task in `trained_tasks`, `"episodes": 1` and `mean_steps` of at
  least 1.
- Where there are several algorithms, the same command with another one's `--algo` exits
  non-zero and the message names the checkpoint path.
- The same command with a `--task` the checkpoint was not trained on exits non-zero, and the
  message names the checkpoint path and the trained tasks. An id that is no task serves when
  every task was trained. A reported score covers only tasks in `trained_tasks`.

## The spec, for RL

Still capture and validate it. `images` may be empty for a state-only locomotion benchmark;
`state` and `action` are not, and the action `layout`, `units` and bounds are exactly what a
reader needs to know whether a checkpoint from elsewhere could ever be run here. Set
`captured_from.category` to `RL`.

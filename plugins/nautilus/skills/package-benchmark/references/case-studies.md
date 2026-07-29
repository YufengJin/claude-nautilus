# Six benchmarks, packaged

Read this when the target is one of these families, or resembles one. Each entry is what
packaging that benchmark actually needed: the classification and why, the environment handle
the smoke test uses, the parts of the spec that are not what a reader would assume, and the
thing that went wrong the first time.

Container, base image, apt groups and rendering libraries are not here — those belong to
`dockerize-repo`, which has already run.

## LIBERO — IL, robosuite, language-conditioned

- **Category** IL. `reward_shaping=True` makes the main criterion pass, but the reward is a
  success boolean; no in-tree baselines, no gym registration, README is entirely VLA
  evaluation. Aux ≈ 2.
- **Smoke handle** `robosuite.make('Lift', robots='Panda', has_renderer=False,
  has_offscreen_renderer=False, use_camera_obs=False, reward_shaping=True)` — `robots` is
  required in robosuite 1.4, which errors without it. Going through `robosuite.make` rather
  than the task suite is what keeps the smoke test free of BDDL files and the tens of
  gigabytes of demonstration data.
- **Spec** Two cameras at the resolution the task was constructed with (`camera_heights`,
  `camera_widths` — not a fixed 128). Both `origin: lower`. `robot0_eef_quat` is **xyzw**.
  7-D `osc_pose_delta`, bounds ±1, gripper at index 6 with open `-1`, close `+1`, binary.
- **Language** `task.language` from the task-suite object. This is the field that used to be
  built and then never sent; `make_env` returns it alongside the environment so it cannot be
  forgotten.
- **Watch for** nested layout `<repo>/libero/libero/…`, so `sys.path` needs the repo root —
  the generated eval client already inserts it.

## RoboCasa — IL, robosuite, large assets

- **Category** IL, same reasoning as LIBERO.
- **Smoke handle** any kitchen task through `robosuite.make` with the renderers off. Textures
  are needed only at render time, so an asset-free smoke test is possible; if the installed
  version hard-requires them anyway, fall back to LIBERO's `Lift`.
- **Spec** Same robosuite shape as LIBERO, but the action is wider on mobile-base tasks —
  read `env.action_space` rather than assuming 7. This is exactly the case the action
  `layout` field exists for: a 7-D policy's numbers have to be placed inside a 12-D box, and
  `space` alone does not say where.
- **Watch for** the kitchen asset download and `macros_private` setup, both of which happen at
  container build time. If the smoke test hits either, `dockerize-repo` did not finish.

## ManiSkill — RL, sb3 mode, gymnasium

- **Category** RL, aux ≈ 5: dense reward, `gym.register`, GPU-parallel envs, horizon in the
  config. Signal 6 misses — its examples import third-party RL libraries instead of shipping
  baselines — so the trainer is sb3, not a dispatcher.
- **Smoke handle** `gym.make('PickCube-v1', render_mode=None)` after `import mani_skill.envs`,
  with `env.action_space.sample()`.
- **Spec** Observations are nested dicts (`agent.*`, `extra.*`, `sensor_data.*`); flatten with
  the dotted key as the spec key and keep the robot interface only. Cameras come from SAPIEN
  and are **not** all bottom-up — check each one rather than copying robosuite's answer.
- **Watch for** the first `gym.make` triggering a PhysX GPU binary download when the image did
  not pre-fetch it. That looks like a hung smoke test.

## RoboTwin — the boundary case

- **Category** ambiguous. SAPIEN environment with a reward, but the shipped training entry
  point is a third-party imitation pipeline, and the aux score can reach 4. **Ask the user**
  rather than picking; record the answer as an override in `history.md`.
- **Smoke handle** the plain task constructor with `render_freq=0`, not the policy evaluator.
- **Watch for** dual-arm tasks: the action is two arms plus two grippers, so the `layout`
  slots and the gripper index are not the single-arm defaults, and a spec copied from LIBERO
  will validate while being wrong.

## loco-mujoco — RL, dispatcher mode, and not a policy-server benchmark

- **Category** RL, aux ≈ 8: multi-term weighted `LocomotionReward`, MJX stateless steps,
  in-tree `loco_mujoco/algorithms/{ppo,gail,amp}_jax.py`, and
  `examples/training_examples/*/experiment.py` to dispatch to.
- **Smoke handle** `RLFactory.make('UnitreeH1')` with
  `np.random.randn(env.info.action_space.shape[0])`. **Not** `ImitationFactory`, which
  downloads a licence-gated model from HuggingFace. `tests/test_task_factories.py` uses the
  same `RLFactory` pattern, which is what makes the snippet a proven one.
- **Spec** No cameras: `images` is empty and that is correct. The state is a long low-
  dimensional vector whose slot layout has to be read from the observation container, and
  actions are joint torques with real physical units — `unitless` would be a lie here.
- **Watch for** treating it as an eval-against-a-server benchmark. It has no such story; the
  worked example in `benchmark.md` is a training command.

## DexterousHands — RL, IsaacGym, short-circuit

- **Category** RL, dispatcher: it ships `bidexhands/algorithms/` with PPO, TRPO, SAC and
  HAPPO, and every task has an explicit reward.
- **Everything else** the short-circuit in `rl-benchmarks.md` applies: no generated trainer,
  no generated eval, no spec capture. The smoke test is the benchmark's own `train.py` for one
  iteration, checked by grepping the log for `Learning iteration 0/1` because `gym.destroy()`
  segfaults at exit on most IsaacGym builds.
- **Watch for** trusting the exit code, and for a `numpy` that a container restart quietly
  downgrades mid-run — a smoke test sampled during that window reports a version nobody
  installed.

## Choosing a starting point

| The target looks like | Start from |
|---|---|
| robosuite, first-run config prompt, language-conditioned | LIBERO |
| robosuite plus a large asset download or a pinned third-party sim | RoboCasa |
| SAPIEN or gymnasium with dense reward and parallel envs | ManiSkill |
| SAPIEN with dual arms or an imitation training entry point | RoboTwin |
| MuJoCo or MJX training library with no server story | loco-mujoco |
| anything importing `isaacgym` | DexterousHands |

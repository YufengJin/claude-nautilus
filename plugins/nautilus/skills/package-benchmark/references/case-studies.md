# Six benchmarks, packaged

Read this when the target is one of these families, or resembles one. Each entry is the part
of packaging that benchmark a reader would not assume: spec surprises and what went wrong
the first time. Their IL/RL verdicts are in `il-vs-rl.md` (Verdicts worth knowing), their
smoke-test build expressions in `smoke-tests.md`.

Container, base image, apt groups and rendering libraries are not here — those belong to
`dockerize-repo`, which has already run.

## LIBERO — IL, robosuite, language-conditioned

- **Spec** Two cameras at the resolution the task is constructed with (`camera_heights`,
  `camera_widths`; the registered spec uses 256, what published checkpoints were trained
  against). Both `origin: lower`. `robot0_eef_quat` is **xyzw**. 7-D `osc_pose_delta`,
  bounds ±1, gripper at index 6 with open `-1`, close `+1`, binary. Language is
  `task.language` from the task-suite object; `make_env` returns it alongside the
  environment.
- **Watch for** nested layout `<repo>/libero/libero/…`, so `sys.path` needs the repo root —
  the generated eval client already inserts it.

## RoboCasa — IL, robosuite, large assets

- **Spec** Same robosuite shape as LIBERO, but the action is wider on mobile-base tasks —
  read `env.action_space` rather than assuming 7. This is exactly the case the action
  `layout` field exists for: a 7-D policy's numbers have to be placed inside a 12-D box, and
  `space` alone does not say where.
- **Watch for** the kitchen asset download and `macros_private` setup, both of which happen at
  container build time. If the smoke test hits either, `dockerize-repo` did not finish.

## ManiSkill — RL, sb3 mode, gymnasium

- **Spec** Observations are nested dicts (`agent.*`, `extra.*`, `sensor_data.*`); flatten with
  the dotted key as the spec key and keep the robot interface only. Cameras come from SAPIEN;
  check each one's origin rather than copying robosuite's answer.
- **Watch for** the first `gym.make` triggering a PhysX GPU binary download when the image did
  not pre-fetch it. That looks like a hung smoke test.

## RoboTwin — the boundary case

- **Category** ambiguous: **ask the user** rather than picking, and record the answer as an
  override in `history.md`.
- **Watch for** dual-arm tasks: the action is two arms plus two grippers, so the `layout`
  slots and the gripper index are not the single-arm defaults, and a spec copied from LIBERO
  will validate while being wrong.

## loco-mujoco — RL, dispatcher mode, and not a policy-server benchmark

- **Spec** No cameras: `images` is empty and that is correct. The state is a long low-
  dimensional vector whose slot layout has to be read from the observation container, and
  actions are joint torques with real physical units — `unitless` would be a lie here.
- **Watch for** treating it as an eval-against-a-server benchmark. It has no such story; the
  worked example in `benchmark.md` is a training command.

## DexterousHands — RL, IsaacGym, short-circuit

- **Category** RL, dispatcher: it ships `bidexhands/algorithms/` with PPO, TRPO, SAC and
  HAPPO, and every task has an explicit reward. The IsaacGym short-circuit in
  `rl-benchmarks.md` applies.
- **Watch for** a `numpy` that a container restart quietly downgrades mid-run — a smoke test
  sampled during that window reports a version nobody installed.

## Choosing a starting point

| The target looks like | Start from |
|---|---|
| robosuite, first-run config prompt, language-conditioned | LIBERO |
| robosuite plus a large asset download or a pinned third-party sim | RoboCasa |
| SAPIEN or gymnasium with dense reward and parallel envs | ManiSkill |
| SAPIEN with dual arms or an imitation training entry point | RoboTwin |
| MuJoCo or MJX training library with no server story | loco-mujoco |
| anything importing `isaacgym` | DexterousHands |

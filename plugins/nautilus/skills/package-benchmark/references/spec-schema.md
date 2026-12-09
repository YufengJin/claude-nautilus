# Writing the benchmark spec

Read this at step 3, before writing `<repo>/.nautilus/benchmark-spec.json`.

The normative schema is `assets/benchmark-spec.schema.json`; `scripts/validate_spec.py`
enforces it plus the cross-field rules. For the shape of a filled spec, read a registered one
with `get_benchmark_spec`; take no value from it.

## The rule that generates all the others

**Every field is required and none has a default.** A spec that annotates only the surprising
case leaves the reader to guess the ordinary one, and a wrong guess raises nothing.

Answer every field from the environment, in the container, at capture time. If a field
cannot be answered, that is a finding to report, not a blank to fill with the usual value.

## Capture

Introspect inside the container, on one task, then on a **different** task from `tasks`. Both
expressions go into `captured_from`, so the cross-check is reproducible by someone who was not
there.

```bash
docker compose -p <slug> -f docker/docker-compose.headless.yaml exec -T <service> python - <<'PY'
import numpy as np
env = <make_expr>                 # the same expression that goes in captured_from.make_expr
obs = env.reset()
obs = obs[0] if isinstance(obs, tuple) else obs
obs = obs if isinstance(obs, dict) else {"observation": obs}
for key, value in sorted(obs.items()):
    arr = np.asarray(value)
    print(f"{key:34s} {str(arr.shape):18s} {arr.dtype} min={arr.min():.4g} max={arr.max():.4g}")
space = env.action_space
print("action", space.shape, space.dtype, space.low, space.high)
PY
```

An observation that nests dicts is flattened, with the dotted path as the spec key. One that
is a single array is the key `observation`.

Run the same block with `verify_make_expr`. If any image shape, any state width, or the
action dimension differs, the spec describes one scene rather than the benchmark — say so and
stop rather than picking one. Set `provenance.cross_task_verified` to `true` only once the
second task has been built and stepped.

### One task

The cross-check is not applicable only when the list in *`tasks`* below, printed
by the benchmark's own code, has exactly one entry; a second task that exists but cannot be
built leaves it unmet. Put that command and its output in `history.md`, set both `verify_*`
fields to `null` and `cross_task_verified` to `false`, and run the block again on that task in
a new process, with a different seed where the API takes one. The comparison above must hold
between the two runs.

## Per-image fields

| Field | How to answer it |
|---|---|
| `shape` | The printed shape, rank 3 always. A `(H, W)` grayscale frame is `(H, W, 1)`. |
| `layout` | `HWC` or `CHW`. Read it off the renderer, not off the shape: `(3, 224, 224)` and `(224, 224, 3)` are both valid images. |
| `dtype` | The printed dtype. |
| `range` | `uint8` (0..255), `unit` (0..1), `signed_unit` (-1..1), `depth_mm`, `depth_m`. Decide from the printed min/max plus the renderer's documentation, not from the dtype alone. |
| `color` | `rgb`, `bgr`, `gray`, `depth16`. Three channels are not necessarily RGB. |
| `origin` | `upper` if row 0 is the top of the scene, `lower` if it is the bottom. Answered per camera from a rendered frame, never from another benchmark's spec. |
| `role` | `primary`, `wrist`, `secondary`, `depth`, `segmentation`. At most one `primary` — it is what a single-camera policy binds to. |

Do not correct anything in the spec. `origin: lower` means the environment emits bottom-up
frames; the policy contract then demands the flip and the client library performs it once. A
spec that describes frames after a correction is wrong for every other consumer.

## Per-state fields

`dim`, `dtype`, and an ordered `layout` of `name:width` slots whose widths sum to `dim`.

The slot list is what lets a policy bind to an unfamiliar benchmark without a hand-written
adapter, and where the quaternion order is stated: name those slots `*_xyzw` or `*_wxyz`,
except as below for `task_*`. Read the order from the environment's own observable registration.

Task-specific keys — per-object poses, aggregated `object-state`, anything whose name changes
with the scene — belong in `dropped_keys`, not in `state`. They are not part of the robot
interface and a policy that binds to them cannot transfer to another task.

A key is dropped whole. One that also holds the robot interface, such as a single flat vector,
stays whole. In it, every slot whose quantity, frame or component order differs between tasks,
or that some task leaves unused, is named `task_*`. Its name states a quaternion order only if
every task uses that order. The key's `notes` give, for each such slot, what it holds on which
tasks, accounting for every entry of `tasks`.

**Then check what dropping them costs, task by task.** Read each task's success predicate and
ask whether a policy holding only what you declared could ever satisfy it. A task whose goal
lives in a key you dropped — or in an object the renderer hides — is **unscoreable through
this interface**. Name every such task, with its reason, in the spec's `notes` and in the task
inventory of `benchmark.md`, so its score is not read as a weak policy's.

## Action fields

| Field | How to answer it |
|---|---|
| `space` | A stable identifier for the control space: `osc_pose_delta`, `joint_position_abs`, `joint_velocity`, `eef_delta_rpy`. Free-form, but the same benchmark must always report the same string. |
| `dim`, `dtype` | From `action_space`. |
| `layout` | Ordered `name:width` slots summing to `dim`. Required even for a 7-D vector: `space` alone does not say where a 7-D policy's numbers belong in a 12-D mobile-manipulation box. |
| `units` | One entry per slot, same order, from the closed vocabulary in the schema. `normalized` means the environment rescales internally; `unitless` is only for a quantity with no physical unit. |
| `low`, `high` | Per-dimension arrays of length `dim`, or the literal `"unbounded"`. JSON has no infinity and an omitted bound reads as an oversight. |
| `gripper` | `index`, `open`, `close`, `binary`. All four, or all four `null` when the action has no gripper dimension. The policy side inverts or binarises based on this. With several grippers, describe the first here and the index, open and close values and continuity of every other one in `action.notes`. |

## Language

`language.required` and `language.source`, both required, even when the answer is that there
is none (`source: "<NONE>"`).

The generated `run_eval.py` returns the instruction from the same function that builds the
environment; `source` tells whoever fills that function where to get it.

## `tasks`

The full list of task ids this benchmark can evaluate, `<suite>/<task>` where
the benchmark has suites and a bare name where it does not. Optional; a spec
without it evaluates `captured_from.env_id` alone.

Write it, though: **a success rate over one task is not the benchmark's
number**. `run_eval.py` takes `--task-suite` to filter this list by
prefix, `--max-tasks` to truncate it, and treats `--episodes` as per task, so a
run is `min(tasks, max_tasks) x episodes`.

One identifier per task, and the suite is its prefix rather than a second
field, so the two cannot drift apart.

## `max_steps`

Optional map of task-id prefix → per-episode step cap, with `default` for the
rest. `run_eval.py` resolves `--max-steps` flag > longest matching prefix >
`default` > 500.

Write it when the benchmark's own evaluation protocol caps episodes per suite. Read the
caps out of its evaluation code or paper, and cite where in `notes`; never make one up,
because a short cap truncates episodes the benchmark would have scored.

```json
"max_steps": {"<suite_a>/": 220, "<suite_b>/": 280, "default": 520}
```

## Validating

Beyond the schema, `validate_spec.py` checks that `shape` agrees with `layout` and `color`,
that `range` is carriable by `dtype`, that state and action slot widths sum to `dim`, that
there is one unit per action slot, that `low <= high` per dimension, that the gripper index
is inside the action and lands in a slot named like a gripper, that its `open` and `close`
lie within `low`..`high`, that `notes` name each `task_*` slot, that the verify task is
another entry of `tasks` with an expression of its own, or `null` when there is no other,
and that no `<UNKNOWN>` survived. `--strict` also fails on the warnings.

It builds no environment. Its `cross-task check:` line repeats what the spec records:
`recorded as done`, `NOT DONE`, or `not applicable` for one task. The evidence is the two
captures.

Errors name the key and both values. Correct the spec from the environment; never relax it
until it passes.

## Acceptance

The validator checks consistency; these check truth. Run them in the container and record each
result and its evidence in `history.md`.

- **Frames.** For every colour or grayscale camera, convert a raw frame to top-down `HWC`
  `uint8` (RGB if it has colour) using only its declared `layout`, `range`, `color` and
  `origin`, and save it. It shows the scene upright with true colours, judged by something
  whose position and colour the scene defines; name it in the image's `notes`. For IL, once the
  library is installed, `policy_websocket.imageops.conform` from the declared tag to that
  format gives the same frame. In a depth frame, a surface at a known distance and image
  position reads that distance there. Both captures' `min`/`max` lie within `range`.
- **State.** On each captured task, away from the reset pose, each slot's slice equals the
  quantity it names, read separately from the simulator in the same state. Each quaternion,
  read in its declared order, gives the rotation the simulator reports for that body. For a
  `task_*` slot, the quantity, frame and order are those `notes` give for the task, and each
  different meaning, unused included, is checked on a task that has it.
- **Action.** From the same state, drive every dimension, one at a time, and observe each on
  its own. The component its slot names responds with the size and direction its declared
  unit implies (for `normalized`, the environment's own scaling), and driving no other
  dimension reproduces that response. For a force or torque, read the simulator's actuator
  value. `low` and `high` are the environment's own bounds.
- **Gripper.** Every gripper opens on its `open` value and closes on its `close` value. A value
  between them acts like one of the two exactly when `binary` is true.
- **Same environment.** `make_expr`, any `verify_make_expr` and `make_env` in `run_eval.py` use
  the same robot, controller and control rate, and for IL the same cameras and resolution. These
  are the settings of the benchmark's evaluation protocol or of its published checkpoints; cite
  the source in `notes`.
- **Tasks.** `tasks` equals the list the benchmark's own code enumerates, every task has had
  the unscoreable check above, and where the protocol caps episodes, `resolve_max_steps` in
  `run_eval.py` gives its cap for every task.

# Writing the benchmark spec

Read this at step 3, before writing `<repo>/.nautilus/benchmark-spec.json`.

The normative schema is `assets/benchmark-spec.schema.json`; a filled example that validates
is `assets/example-spec.libero.json`. `scripts/validate_spec.py` enforces both the schema and
the cross-field rules, and reads its vocabularies out of the schema file so there is one
place to change a value.

## The rule that generates all the others

**Every field is required and none has a default.** A spec that annotates only the surprising
case leaves the reader to supply the ordinary one from habit, and habit says frames are
top-down RGB HWC uint8. Half the frames in robot learning are bottom-up. openpi shipped an
undeclared CHW/HWC split that survived months of passing runs, because a transposed image
produces a finite loss, a moving arm and a slightly worse number.

So: answer every field from the environment, in the container, at capture time. If a field
cannot be answered, that is a finding to report, not a blank to fill with the usual value.

## Capture

Introspect inside the container, on one task, then on a **different** task. Both expressions
go into `captured_from`, so the cross-check is reproducible by someone who was not there.

```bash
docker compose -f docker/docker-compose.headless.yaml exec -T <service> python - <<'PY'
import numpy as np
env = <make_expr>                 # the same expression that goes in captured_from.make_expr
obs = env.reset()
obs = obs[0] if isinstance(obs, tuple) else obs
for key, value in sorted(obs.items()):
    arr = np.asarray(value)
    print(f"{key:34s} {str(arr.shape):18s} {arr.dtype} min={arr.min():.4g} max={arr.max():.4g}")
space = env.action_space
print("action", space.shape, space.dtype, space.low, space.high)
PY
```

The printed `min`/`max` are what decide `range`, and the printed `shape` plus the source of
the frame decide `layout`. Neither is a guess.

Run the same block with `verify_make_expr`. If any image shape, any state width, or the
action dimension differs, the spec describes one scene rather than the benchmark — say so and
stop rather than picking one.

## Per-image fields

| Field | How to answer it |
|---|---|
| `shape` | The printed shape, rank 3 always. A `(H, W)` grayscale frame is `(H, W, 1)`. |
| `layout` | `HWC` or `CHW`. Read it off the renderer, not off the shape: `(3, 224, 224)` and `(224, 224, 3)` are both valid images and the validator can only catch the case where the channel count is unambiguous. |
| `dtype` | The printed dtype. |
| `range` | `uint8` (0..255), `unit` (0..1), `signed_unit` (-1..1), `depth_mm`, `depth_m`. Decide from the printed min/max plus the renderer's documentation, not from the dtype alone — a float frame in 0..255 is a real thing. |
| `color` | `rgb`, `bgr`, `gray`, `depth16`. Three channels are not necessarily RGB; OpenCV-derived pipelines emit BGR. |
| `origin` | `upper` if row 0 is the top of the scene, `lower` if it is the bottom. **robosuite, LIBERO, RoboCasa, MuJoCo's OpenGL path and SAPIEN's default all emit `lower`.** Check by rendering one frame and comparing the mean of the first 16 rows against the last 16: the ceiling is brighter than the floor in nearly every scene. |
| `role` | `primary`, `wrist`, `secondary`, `depth`, `segmentation`. At most one `primary` — it is what a single-camera policy binds to. |

Do not correct anything in the spec. `origin: lower` means the environment emits bottom-up
frames; the policy contract then demands the flip and the client library performs it once, in
tested code. A spec that says `upper` because the eval script flips first is a spec that is
wrong for every other consumer.

## Per-state fields

`dim`, `dtype`, and an ordered `layout` of `name:width` slots whose widths sum to `dim`.

The layout is the point. `dim: 39` says nothing; the slot list is what lets a policy bind to
an unfamiliar benchmark without a hand-written adapter, and it is the only place the
quaternion question gets answered. Name quaternion slots `*_xyzw` or `*_wxyz` — MuJoCo stores
`wxyz` and robosuite hands out `xyzw`, and nothing downstream can tell which it received.

Read the order from the environment's own observable registration, not from the alphabet and
not from another benchmark's spec.

Task-specific keys — per-object poses, aggregated `object-state`, anything whose name changes
with the scene — belong in `dropped_keys`, not in `state`. They are not part of the robot
interface and a policy that binds to them cannot transfer to another task.

**Then check what dropping them costs, task by task.** Read each task's success predicate and
ask whether a policy holding only what you declared could ever satisfy it. A task whose goal
lives in a key you dropped — or in an object the renderer hides — is **unscoreable through
this interface**, and the spec has to say so, by name, next to the task list. Measured case:
ManiSkill's `PickCube-v1` succeeds when the cube sits within 2.5 cm of `goal_site` and the
arm is static. `goal_site` is registered in `_hidden_objects`, so it is never drawn in any
camera frame, its pose is re-randomised in three axes every reset, and `extra.goal_pos` sits
in `dropped_keys`. A camera+proprioception policy therefore cannot know where to put the
cube; it scored 6% while `PushCube-v1` (visible target marker) scored 72% and `StackCube-v1`
(target is the other cube) 60% — same checkpoint, same server, same contract, one run apart.
Without that note the 6% reads as a weak policy instead of an unanswerable question.

## Action fields

| Field | How to answer it |
|---|---|
| `space` | A stable identifier for the control space: `osc_pose_delta`, `joint_position_abs`, `joint_velocity`, `eef_delta_rpy`. Free-form, but the same benchmark must always report the same string. |
| `dim`, `dtype` | From `action_space`. |
| `layout` | Ordered `name:width` slots summing to `dim`. Required even for a 7-D vector: `space` alone does not say where a 7-D policy's numbers belong in a 12-D mobile-manipulation box. |
| `units` | One entry per slot, same order, from the closed vocabulary in the schema. `normalized` means the environment rescales internally — say that rather than letting a reader assume metres. |
| `low`, `high` | Per-dimension arrays of length `dim`, or the literal `"unbounded"`. JSON has no infinity and an omitted bound reads as an oversight. |
| `gripper` | `index`, `open`, `close`, `binary`. All four, or all four `null` when the action has no gripper dimension. An absent block and an unanswered question look identical, and the policy side has to invert or binarise based on this. |

## Language

`language.required` and `language.source`, both required, even when the answer is that there
is none (`source: "<NONE>"`).

This block exists because of a specific failure: the eval client built a task string that no
server ever read, so every language-conditioned checkpoint was prompted with the empty string
for months. Nothing raised. The generated `run_eval.py` returns the instruction from the same
function that builds the environment, so the two cannot drift apart, and `source` is what
tells whoever fills that function where to get it.

## `tasks`

The full list of task ids this benchmark can evaluate, `<suite>/<task>` where
the benchmark has suites and a bare name where it does not. Optional; a spec
without it evaluates `captured_from.env_id` alone.

Write it, though. A benchmark is a suite and **a success rate over one task is
not the benchmark's number** — it is one scene, and a policy that overfits one
scene reports 1.0. `run_eval.py` takes `--task-suite` to filter this list by
prefix, `--max-tasks` to truncate it, and treats `--episodes` as per task, so a
run is `min(tasks, max_tasks) x episodes`.

One identifier per task, and the suite is its prefix rather than a second
field: two identifiers for the same thing drift, and the one that drifts is
always the one nothing validates.

## `max_steps`

Optional map of task-id prefix → per-episode step cap, with `default` for the
rest. `run_eval.py` resolves `--max-steps` flag > longest matching prefix >
`default` > 500 (1000 for RL).

Write it when the benchmark's own evaluation protocol caps episodes per suite
— LIBERO's five suites cap at five different lengths, and those numbers are
benchmark knowledge, not eval-script constants. Read them out of the
benchmark's own evaluation code or paper, and cite where in `notes`. A cap you
made up truncates episodes the benchmark would have scored.

```json
"max_steps": {"libero_spatial": 220, "libero_object": 280, "default": 520}
```

## Validating

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/skills/package-benchmark/scripts/validate_spec.py" \
    <repo>/.nautilus/benchmark-spec.json
```

Beyond the schema it checks that `shape` agrees with `layout` and `color`, that `range` is
carriable by `dtype`, that state and action slot widths sum to `dim`, that there is one unit
per action slot, that `low <= high` per dimension, that the gripper index is inside the
action and lands in a slot named like a gripper, that the verify task is not the main task,
and that no `<UNKNOWN>` survived. `--strict` also fails on the warnings.

Errors name the key and both values. Fix them from the environment; never by relaxing the
spec until it passes.

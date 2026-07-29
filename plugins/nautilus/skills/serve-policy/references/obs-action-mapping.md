# Mapping a checkpoint onto the contract

The knowledge this skill exists to carry: what a policy actually consumes, what
it actually emits, and which of the two ends fixes each discrepancy.

## The division of labour

There are exactly two places a conversion can live, and putting one in the wrong
place is how a run becomes plausible instead of correct.

| Conversion | Where it lives |
|---|---|
| Resize, transpose, BGR→RGB, vertical flip, dtype | **The contract.** Declare what the model needs; the client converts once, in tested library code, and the tag makes a mismatch an error |
| The model's own output quirks: a `[0,1]` gripper, a reversed sign, a permuted action order, de-normalisation by dataset statistics | **`get_action`.** Undo them so what leaves the server really is the space named in `ActionSpec.space` |
| Anything the client must do that the contract cannot express | **The client, and the record.** Say so under "Known deviations" in `serving.md` |

The invariant: *what leaves `get_action` matches the declared `space`, in
physical un-normalised units.* Everything upstream of that is the contract's job.

## Reading the repository

Rank the sources, because they disagree:

1. **The training-time transform and the dataset statistics.** The resolution,
   the channel order, the normalisation and the action space the checkpoint was
   fitted to. This is the fact of record.
2. **The dataset conversion script** (RLDS, LeRobot). It is where a flip or a
   channel swap is silently baked in.
3. **The repository's eval or demo script.** Written against one simulator, so
   its preprocessing is that simulator's. Take the entry point and the checkpoint
   id from it, not the shapes.
4. **The model config.** `chunk_size`, `pred_horizon`, `n_action_steps`,
   `action_dim`, control frequency.

If (1) and (3) disagree, (1) wins and the difference goes in the record.

## Images

**Shape.** The training resolution, not the simulator's. A 256 × 256 renderer
feeding a 224 × 224 checkpoint is the normal case: declare 224 and let the
client do the letterboxed resize.

**Layout.** `HWC` for anything built on TensorFlow, RLDS, PIL or OpenCV; `CHW`
for a torchvision or timm stem that was handed a tensor. Read the first
`permute`/`transpose` in the preprocessing chain and declare what comes *out* of
it. Nothing is ever inferred from shape: `(3,224,224)` and `(224,224,3)` are both
"an image" to a codec, which is why the tag exists.

**Colour.** `rgb` unless the pipeline goes through `cv2.imread` or
`cv2.cvtColor`, which produce `bgr`. A BGR frame fed to an RGB-trained model is
not an error at any layer; it is a few points of success rate.

**Origin.** `upper` means row 0 is the top of the scene, the ordinary image
convention and what almost every checkpoint was trained on. Anything rendering
through OpenGL emits `lower`: robosuite, LIBERO, RoboCasa, MuJoCo's default
renderer, Isaac. Declare `origin="upper"` in `CameraSpec` and the client flips —
do not also flip inside `get_action`, which restores the bug.

`origin` covers the **vertical** flip only. Some published LIBERO pipelines apply
`img[::-1, ::-1]`, both axes, because the RLDS conversion did; if the training
data was built that way the horizontal mirror is genuinely part of the model's
expected input, it has no field in the contract, and it must be done by the
client and written down as a known deviation.

**Depth.** `color="depth16"`, `C == 1`, a 16-bit integer dtype, `units="mm"`
unless the model was trained on something else. `codec` must be `raw` or `png`;
JPEG on a depth buffer is refused in both directions because it is data
corruption, not compression.

**Calibration.** If the client declared `intrinsic_cv` and the contract demands a
different size or origin, the library republishes a corrected matrix — the flip
and the letterbox both move where a world point lands. Do not echo the client's
matrix unchanged.

## State

Declare `dim`, `dtype` and — always — `layout`, an ordered tuple of
`"<name>:<width>"` whose widths sum to `dim`. Common layouts:

| Stack | Typical `dim` | Layout |
|---|---|---|
| robosuite / LIBERO end-effector proprioception | 8 | `("eef_pos:3", "eef_axangle:3", "gripper:2")` |
| Franka joint space | 8 | `("joint_pos:7", "gripper:1")` |
| Franka joint space with velocities | 15 | `("joint_pos:7", "joint_vel:7", "gripper:1")` |
| LeRobot `observation.state`, single arm | 6–7 | dataset-defined; read `info.json`, never guess |
| Quaternion-carrying stacks | 9 | `("eef_pos:3", "eef_quat:4", "gripper:2")` |

Three traps live in this vector:

- **Axis-angle versus quaternion.** A 3-slot rotation is axis-angle, a 4-slot one
  is a quaternion, and `w`-first versus `w`-last is not visible in the width.
  Name it: `eef_quat_wxyz:4`.
- **The two-element gripper.** robosuite reports both finger joints, so
  `gripper:2`, while most policies consume one number. Slicing the wrong element
  gives a value that moves in the right direction and the wrong range.
- **Radians versus degrees, metres versus centimetres.** Neither is visible in
  the array. If the checkpoint was trained on something unusual, convert in
  `get_action` and say so in the record.

## Actions

Declare `space` with a name that means something, and make `get_action` deliver
that space. The identifiers in use:

| `space` | Meaning |
|---|---|
| `osc_pose_delta` | robosuite OSC_POSE: `[dx, dy, dz, drx, dry, drz, gripper]`, each in `[-1, 1]`, gripper `-1` open and `+1` close |
| `eef_delta_rpy` | Cartesian delta with roll/pitch/yaw instead of axis-angle |
| `joint_position_abs` | absolute joint targets, radians |
| `joint_velocity` | joint velocity targets |

### Gripper conventions

The single most common silent inversion. Establish two facts, in this order:

1. **The model's raw output range.** `[0, 1]` (OpenVLA, most RLDS-trained VLAs)
   or `[-1, 1]` (robosuite-native training, most diffusion and ACT policies).
2. **Which end is open.** Read the training data, not the eval script.

Then, inside `get_action`, convert to the declared space's convention:

```python
g = chunk[:, -1]
if model_range_is_unit:          # [0, 1] -> [-1, 1]
    g = 2.0 * g - 1.0
if model_open_sign != space_open_sign:
    g = -g
chunk[:, -1] = g
```

Worked cases:

| Checkpoint | Raw gripper | Declared space | Transform in `get_action` |
|---|---|---|---|
| OpenVLA on LIBERO | `[0,1]`, `1` = open | `osc_pose_delta` (`-1` open) | rescale, then negate |
| Diffusion policy trained on robosuite | `[-1,1]`, `+1` = open | `osc_pose_delta` | negate |
| LeRobot ACT trained on robosuite | `[-1,1]`, `-1` = open | `osc_pose_delta` | none |
| pi0 / openpi | policy-specific; read the norm stats | as trained | de-normalise only |

Record which of the four you concluded and from what evidence. A gripper that
opens when it should close still produces motion, a finite loss and a plausible
video.

### De-normalisation

If the model emits normalised actions, `get_action` must un-normalise them
before returning, and `unnorm_key` names *which* statistics were used
(`"libero_object"`, a LeRobot dataset id, `None` for a model that emits physical
units unconditionally). The contract promises physical units; a normalised chunk
that satisfies `low`/`high` by accident is exactly the failure this field exists
to make visible.

`low` and `high` are advisory bounds in the space's own units, not a promise that
the server clipped. Write them anyway: they are what lets a client notice that a
chunk is an order of magnitude out.

### Padding a narrow action into a wide one

A 7-D Franka OSC checkpoint driving RoboCasa's 12-D box needs six of those
numbers in specific slots, and `space` alone says nothing about where. Declare
`ActionSpec.layout`, e.g. `("eef_pos:3", "eef_axangle:3", "gripper:1")`, and let
the client place them. Padding invented inside `get_action` is padding no
contract can check.

### Horizon, dt and execution horizon

- `horizon` is what the model predicts. 1, 4, 8, 10, 16, 25, 50, 64 and 100 all
  occur in the wild.
- `dt` is seconds between rows, `1 / control_hz`. LIBERO and robosuite run at
  20 Hz, so `dt = 0.05`.
- `recommended_execute_horizon` is how many rows to execute before asking again.
  Take it from the paper or the repo's eval loop. It is usually a small fraction
  of `horizon`, and setting it to `horizon` turns closed-loop control open-loop.
  The generated client obeys this declaration automatically; the server is the
  only side that sets the cadence (see `contract-fields.md`).
- `actions[0]` is the action for the step the observation carried. Return the
  chunk starting at the current step; the client drops stale leading rows itself.

## Where each failure comes from

| The run looks like | Read again |
|---|---|
| Motion mirrored, otherwise sensible | `origin`, then the dataset conversion for a second flip |
| Reaches confidently to the wrong place | `layout`, or an axis-angle/quaternion mix-up in the state |
| Grasps at the right moment, drops the object | gripper sign or range |
| Motion an order of magnitude too small or too large | missing de-normalisation, or metres/centimetres |
| Fine for a few steps, then drifts | execution horizon too long, or `merge` wrong |
| Fine in episode 1, wrong in episode 2 | `reset()` |

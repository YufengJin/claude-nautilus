# Mapping a checkpoint onto the contract

What to establish about a checkpoint, which source decides it, and which end
performs each conversion. How to check the result is in `SKILL.md`, *Acceptance
criteria*; only the scoring for *Timing* is here.

## The division of labour

| Conversion | Where it lives |
|---|---|
| Letterboxed resize, transpose, colour, vertical flip, dtype | **The contract.** Declare what the model needs; the client converts once, in tested library code. Never repeat one in `get_action` |
| The model's own output conventions: gripper range and sign, action order, unusual units, de-normalisation by dataset statistics | **`get_action`.** Convert them so what leaves the server really is what `ActionSpec` declares |
| A state unit or representation the model reads and the client does not send | **`get_action`**, and the record |
| Anything else the training data implies that the contract cannot express | **`get_action`, and the record.** List it under "Known deviations" in `serving.md`, with the training source that shows it |

The invariant: *what leaves `get_action` matches the declared `space` and
`layout`, with the dataset normalisation undone.*

## Reading the repository

Rank the sources:

1. **The training-time transform and the dataset statistics.** The resolution,
   the channel order, the normalisation and the action space the checkpoint was
   fitted to. This is the fact of record.
2. **The dataset conversion script** (RLDS, LeRobot). Whatever it does to a frame
   or an action is part of the training data.
3. **The repository's eval or demo script.** Take the entry point and the
   checkpoint id from it, not the shapes.
4. **The model config.** `chunk_size`, `pred_horizon`, `n_action_steps`,
   `action_dim`, control frequency.

If (1) and (3) disagree, (1) wins and the difference goes in the record.

## Images

- **Shape:** the training resolution, not the simulator's.
- **Layout and colour:** what comes *out* of the preprocessing chain, read from
  its code. Nothing is ever inferred from shape.
- **Origin:** the row order of the frames the model was trained on; `upper` means
  row 0 is the top of the scene. It covers the **vertical** flip only; any other
  mirror in the training data has no field: `get_action` applies it to the
  frame it receives, in the declared origin, and it is a known deviation.
- **Depth:** `color="depth16"`, and `units="mm"` unless the model was trained on
  something else.
- **Calibration:** leave `intrinsic_cv` unset and the library publishes the
  client's matrix corrected for the flip and the letterbox. A matrix the policy
  sets itself is published as is, so it must describe the frame `spec()` demands.

## State

Declare `dim`, `dtype` and always `layout`, an ordered tuple of
`"<name>:<width>"` whose widths sum to `dim`, for example
`("eef_pos:3", "eef_axangle:3", "gripper:2")` or `("joint_pos:7", "gripper:1")`.

Take slots, order, units and which gripper elements the model reads from the
dataset's metadata and conversion code; none of them follows from the width.
When that code derived the vector from other quantities (a rotation converted,
arrays concatenated), declare those quantities as the inputs, one `StateSpec`
each with the names the code read as aliases, and derive the vector in
`get_action`. A slot name states its representation and component order, as in
`eef_quat_wxyz:4`.

## Actions

Declare `space` with a name that means something, and make `get_action` deliver
that space. The identifiers in use:

| `space` | Meaning |
|---|---|
| `osc_pose_delta` | robosuite OSC_POSE: `[dx, dy, dz, drx, dry, drz, gripper]`, each in `[-1, 1]`, gripper `-1` open and `+1` close |
| `eef_delta_rpy` | Cartesian delta with roll/pitch/yaw instead of axis-angle |
| `joint_position_abs` | absolute joint targets, revolute joints in radians |
| `joint_velocity` | joint velocity targets |

**Units.** The wire has no field for them, so `layout` always carries them: every
slot name states its quantity and unit and, for a gripper, the values that mean
open and closed, as in `("joint_pos_rad:6", "gripper_0closed_1open:1")`.
Dimensions that differ in any of these go in separate slots. `space`, `low` and
`high` agree with the slots; if no meaning above does, choose another identifier.

**Gripper.** Establish the model's raw output range, then which end is open, from
the training data and not the eval script. Convert to the declared convention in
`get_action`, and record both facts with their evidence. If the evidence does not
settle it, leave `<UNKNOWN_GRIPPER>` in `get_action`, which
`check_policy_server.py` refuses, rather than a no-op that claims the conventions
match.

**De-normalisation.** `get_action` un-normalises before returning, and
`unnorm_key` names *which* statistics it used (`"libero_object"`, a LeRobot
dataset id, `None` for a model that emits physical units unconditionally).

**Bounds.** `low` and `high` are advisory, in the slots' units, and no promise
that the server clipped. Write them anyway, so that a client can check the scale
of a chunk.

**Width.** When the environment's action is wider than the checkpoint's, the
client places the slots. `get_action` never pads a row: no contract can check
padding invented there.

**Horizon and `dt`.** `horizon` is what the model predicts, and `dt` is the
seconds between rows, `1 / control_hz`. `recommended_execute_horizon` is a
different number: see `contract-fields.md`, `ActionSpec`. Return the chunk
starting at the observation's own step; the client drops stale leading rows
itself.

## Timing

Choose the steps before scoring any, spread over each of several recorded
episodes. For each shift `s` from -5 to 5, compare row `i` served for step `t`
with the recorded action at `t + i + s` of the same episode. Use only the
`(t, i)` pairs for which it exists at all eleven shifts, so that every shift
scores the same rows. The score is the mean absolute error over those rows, with
each dimension that varies divided by its recorded standard deviation.

- **passed**: 0 scores strictly lowest on all episodes together, and again with
  each one left out in turn.
- **failed**: one other shift scores strictly lowest in every one of those.
- Anything else, a single episode included, does not decide: score a larger
  sample that contains this one. With no recorded data left to add, it is
  **unverified**.

Record every sample scored: its episodes, steps and rows, and the score at each
shift.

# Mapping rules

`scripts/train-generator/render_mapper.py` produces a `map_to_p_batch(record) -> dict` function from a diff between the dataset's `batch_schema` (B) and the policy's `training.batch_schema` (P). The diff yields a list of typed mismatches; each mismatch contributes one block of code to the rendered function. If any mismatch cannot be expressed by the rules below, `MapperUnsolvable` is raised with a human-readable diff report.

## Key matching strategy

1. **Exact name** — if `B` has the same key as `P`, they are paired (no rename).
2. **Kind hint** — if a `P` key has `kind=image_primary`, the first unused `B` key with the same kind matches; same for `image_wrist`, `image_other`, `proprio_*`, `action`, `task_text`.
   - Special case: `proprio_state` on the `P` side matches **any** `proprio_*` on the `B` side. (Policy specs typically use the catch-all `proprio_state`; benchmark specs may use fine-grained `proprio_joint` / `proprio_pos` / `proprio_gripper`.)

If a required `P` key cannot be paired, the diff is `MapperUnsolvable`. Optional keys are not yet supported; every key in `P.training.batch_schema` is treated as required.

## Mismatch types and their rendered code

### `KeyRemapMismatch(b_key, p_key)`

Triggered when the matched names differ.

```
out["{p_key}"] = record["{b_key}"]
```

### `DimSliceMismatch(p_key, b_key, from_dim, to_dim)`

Triggered when matched shapes differ only in the trailing integer dim, with `B > P`. Renders a slice on the trailing axis:

```
out["{p_key}"] = out["{p_key}"][..., :{to_dim}]
```

### `QuatToAxisangleMismatch(p_key, b_key, quat_layout)`

Triggered for **action** keys when `B` last-dim = `P` last-dim + 1, both 1-D trailing, and `B`'s `notes` field contains the substring "quat". Renders a scipy-based conversion:

```
_xyz = out["{p_key}"][..., :3]
_quat = out["{p_key}"][..., 3:7]
_rotvec = Rotation.from_quat(<layout-aware-slice>).as_rotvec()
out["{p_key}"] = np.concatenate([_xyz, _rotvec], axis=-1)
```

`quat_layout` is `xyzw` (scipy default) or `wxyz` (reordered to xyzw before passing to scipy).

### `GripperInvertMismatch(p_key, b_key, gripper_index, b_open, b_close, p_open, p_close)`

Triggered when both spec sides supply `gripper_convention.{open, close}` and the values differ. Renders an arithmetic flip on the gripper axis:

```
out["{p_key}"][..., {gripper_index}] = ({b_open + b_close}) - out["{p_key}"][..., {gripper_index}]
```

This works for both binary `0/1`-coded grippers (where the reflection collapses to `1 - x`) and continuous `[-1, +1]`-coded grippers (`0 - x = -x`).

## Unsolvable cases (raise `MapperUnsolvable`)

- An image's spatial dims or channel count differ. Resize / crop is **not** auto-handled. Configure the loader to emit the right resolution (e.g. lerobot supports per-feature resize via init kwargs) or add a wrapper.
- Trailing-dim slice would have to **expand** (P > B) — there's no rule for synthesizing missing dims. Surface as unsolvable.
- A required `P` key has no `B` candidate by either exact-name or kind match.
- Quat layout cannot be inferred (no `notes` hint) — error message suggests adding `notes: "xyz_quat (xyzw)"` or `(wxyz)` to the action's batch_schema entry.

## Why this is separate from `policy_server.py`'s mapper

The cross-eval naive server (`scripts/policy-generator/render_policy_server.py:65-114`) implements an *inference-time* version of the same conceptual rules but at single-observation granularity (rather than batch-record granularity). Two separate copies are intentional:

- The training mapper consumes batched dict records (often with leading time dim) and is invoked once per `__getitem__`.
- The inference mapper consumes a single observation dict from the WebSocket protocol and is invoked once per env step.

We will refactor to a shared `scripts/common/obs_action_mapper.py` only after a third use case demands it (Karpathy guideline: simplicity first).

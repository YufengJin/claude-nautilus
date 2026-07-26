# What the mapper can and cannot express

Read this when the render raises `MapperUnsolvable`, or when you are deciding
whether a batch-schema difference needs a spec change or a loader option.

`lib/train-generator/render_mapper.py` diffs the dataset's `batch_schema` (B)
against the policy's `training.batch_schema` (P) and emits one
`map_to_p_batch(record) -> dict` function, inlined into the rendered training
script. Each difference it recognises contributes one block of code. Anything it
does not recognise raises `MapperUnsolvable` with a printed diff report, and
nothing is written.

## How keys get paired

1. **Exact name.** Same key on both sides pairs with no rename.
2. **Kind hint.** A P key with `kind: image_primary` takes the first unused B key
   of the same kind; likewise `image_wrist`, `image_other`, `proprio_*`, `action`,
   `task_text`.
3. **`proprio_state` is a catch-all.** A P key of that kind matches any
   `proprio_*` on the B side. Policy specs tend to use the catch-all while
   benchmark specs are fine-grained (`proprio_joint`, `proprio_gripper`).

Every key in P is required. There is no notion of an optional input, so a P key
with no B candidate is unsolvable — the fix is to add the missing key to the
dataset's loader options so the reader emits it, not to delete it from P.

## The six rules

| Rule | Fires when | Emitted |
|---|---|---|
| `KeyRemapMismatch` | paired names differ | `out[p] = record[b]` |
| `DimSliceMismatch` | trailing dim B > P, all leading dims equal | slice `[..., :p_dim]` |
| `DimPadMismatch` | trailing dim P > B | zero-pad the last axis to P's width |
| `QuatToAxisangleMismatch` | **action** key, B's last dim is P's + 1, and B's `notes` contains `quat` | scipy `Rotation.from_quat(...).as_rotvec()`, xyz kept |
| `ImagePreprocessMismatch` | image kind, B `uint8` HWC, P float and CHW, same H and W | `/255`, then permute to channels-first |
| `GripperInvertMismatch` | both sides declare `gripper_convention.open`/`.close` and they differ | `(b_open + b_close) - out[p][..., i]` |

Two of these exist because they showed up twice each in real runs rather than
because they were designed: `DimPadMismatch` (an ACT model hardcoding
`action_dim=14` against LIBERO's 7) and `ImagePreprocessMismatch` (both Diffusion
Policy and ACT needed the same uint8-HWC to float-CHW conversion). Treat a third
recurrence of any unsolvable case the same way — add a rule, do not hand-patch a
rendered file.

The gripper flip is arithmetic reflection, so it covers binary `0/1` grippers
(`1 - x`) and continuous `[-1, 1]` ones (`-x`) with the same expression.

## Unsolvable, and what to do instead

- **Image spatial dims or channel count differ.** No resize or crop is generated.
  Configure the reader to emit the right resolution — LeRobot supports per-feature
  resize through its init kwargs — or wrap the dataset.
- **A trailing dim would have to be invented in the middle**, e.g. P wants
  `[T, chunk, A]` and B yields `[T, A]`. Chunking is a loader concern:
  `delta_timestamps` for LeRobot, a horizon option for HDF5 readers.
- **Quaternion layout cannot be inferred.** The rule needs the word `quat` in B's
  `notes` for the action key, plus `wxyz` there if the layout is not scipy's
  `xyzw`. Add `notes: "xyz_quat (wxyz)"` to the dataset spec and re-render.
- **Gripper flip needed but the column index differs between sides.** One rule
  cannot both move a column and flip its convention. Align the index in whichever
  spec is wrong, or pre-process the dataset.
- **A required P key has no B candidate** by name or by kind.

Every one of these is fixed in a spec or in `loader.options`. None is fixed by
editing the rendered script, which the next render overwrites.

## Why this is not the inference mapper

`lib/policy-generator/render_policy_server.py` implements the same conceptual
rules — key remap, quaternion conversion, gripper inversion — at a different
point in the lifecycle: one observation per environment step, arriving over the
wire, versus one batched record per `__getitem__` with a leading time dimension.
The two are deliberately separate copies. Merge them when a third caller appears,
not before.

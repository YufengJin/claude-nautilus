# What the mapper can and cannot express

Read this when the render raises `MapperUnsolvable`, or when you are deciding
whether a batch-schema difference needs a spec change or a loader option.

`lib/train-generator/render_mapper.py` diffs the dataset's `batch_schema` (B)
against the policy's `training.batch_schema` (P) and emits one
`map_to_p_batch(record) -> dict` function, inlined into the rendered training
script. Each shape difference below contributes one block of code; any other
raises `MapperUnsolvable`, which carries a `diff_report`, and nothing is written.

## How keys get paired

1. **Exact name.** Same key on both sides pairs with no rename.
2. **Kind hint.** A P key takes the first unused B key of the same `kind`.
3. **`proprio_state` is a catch-all.** A P key of that kind matches any
   `proprio_*` on the B side.

Pairing compares names and kinds, never contents. Every key in P is required and
there is no optional input: never delete a P key to make the render pass. A key
the reader does not emit comes from `loader.options`.

## The six rules

A key whose two shapes agree after the leading `null`s are dropped is copied
unchanged, whatever its dtype. The gripper rule is independent of shape.

| Rule | Fires when | Emitted |
|---|---|---|
| `KeyRemapMismatch` | paired names differ | `out[p] = record[b]` |
| `QuatToAxisangleMismatch` | **action** key, leading dims equal, B's last dim is P's + 1, and B's `notes` contains `quat` | scipy `Rotation.from_quat(...).as_rotvec()` on columns 3–6; the other columns and the dtype are kept |
| `DimSliceMismatch` | trailing dim B > P, all leading dims equal, and the quaternion rule did not fire | slice `[..., :p_dim]` |
| `DimPadMismatch` | trailing dim P > B, all leading dims equal | zero-pad the last axis to P's width |
| `ImagePreprocessMismatch` | image kind, B `uint8` HWC, P float and CHW, same H and W | `/255`, then permute to channels-first |
| `GripperInvertMismatch` | both sides declare numeric `open` and `close`, either value differs, and a P key has kind `action` | on column `i`, the linear map taking B's `open` and `close` to P's |

The quaternion is read as `xyzw`, or as `wxyz` when B's `notes` contains `wxyz`.

If either side leaves its gripper convention undeclared, the two are read as
identical. `i` is P's `index` (default -1); B's `index` defaults to P's. Each
counts in its own array, and B's follows the column through the quaternion rule.

The keys of the mapped batch are P's dotted keys. With `training.batch_structure`
`nested`, the dots become nested dicts.

## Unsolvable

- A required P key has no B candidate by name or by kind.
- The number of dims differs, or a dim other than the last one does, outside the
  image rule. The mapper never resizes an image or creates a dimension, such as a
  chunk. When only the last dim differs, slice and pad apply to images too.
- The gripper rule fires, but the two columns differ, one is outside its array, or B's
  `open` equals its `close`.

Change only a spec, to match the data or the trainer as it really is, or
`loader.options`, within the keys in `references/dataset-modes.md`. If neither can
express the difference, it is unsupported: report it and stop.

## Not the inference mapper

This mapper is training-only. At serve time conversions belong to the observation
contract and `get_action` (`skills/serve-policy/references/obs-action-mapping.md`);
do not route serving through this code.

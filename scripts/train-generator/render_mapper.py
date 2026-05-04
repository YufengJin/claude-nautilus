#!/usr/bin/env python3
"""Render the dataloader-side mapper that converts a benchmark/lerobot batch
record into the policy trainer's expected batch.

This is the training-time twin of `scripts/policy-generator/render_policy_server.py`'s
prepare_obs/postprocess; we deliberately keep them separate (Karpathy guideline:
no premature shared library).

Public surface:
    compute_diff(p_batch_schema, b_batch_schema, p_gripper=None, b_gripper=None) -> list[Mismatch]
    render_key_remap(mismatch) -> str
    render_dim_slice(mismatch) -> str
    render_quat_to_axisangle(mismatch) -> str
    render_gripper_invert(mismatch) -> str
    render_full(p_batch_schema, b_batch_schema, p_gripper=None, b_gripper=None) -> str
    MapperUnsolvable

Mismatch dataclasses are immutable; the mapper renders one composed function
`map_to_p_batch(record)` whose body applies the mismatches in order.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Sequence


PROPRIO_KINDS = {
    "proprio_state", "proprio_pos", "proprio_quat", "proprio_axisangle",
    "proprio_joint", "proprio_velocity", "proprio_gripper", "proprio_other",
}
IMAGE_KINDS = {"image_primary", "image_wrist", "image_other"}


@dataclass(frozen=True)
class KeyRemapMismatch:
    b_key: str
    p_key: str


@dataclass(frozen=True)
class DimSliceMismatch:
    p_key: str
    b_key: str
    from_dim: int
    to_dim: int  # to_dim < from_dim; we emit `[..., :to_dim]`


@dataclass(frozen=True)
class QuatToAxisangleMismatch:
    p_key: str
    b_key: str
    quat_layout: str = "xyzw"  # xyzw | wxyz; affects scipy Rotation construction


@dataclass(frozen=True)
class GripperInvertMismatch:
    p_key: str
    b_key: str
    gripper_index: int
    b_open: float
    b_close: float
    p_open: float
    p_close: float


@dataclass(frozen=True)
class DimPadMismatch:
    """Pad B's trailing dim with zeros to reach P's larger trailing dim.

    Sibling of DimSliceMismatch but for the P > B case (e.g. ACT model
    hardcodes action_dim=14 but libero benchmark provides 7-dim actions —
    mapper auto-emits torch.cat with zeros instead of forcing wrapper code)."""
    p_key: str
    b_key: str
    from_dim: int   # B trailing dim (smaller)
    to_dim: int     # P trailing dim (larger); to_dim > from_dim


@dataclass(frozen=True)
class ImagePreprocessMismatch:
    """Convert B's uint8 channels-last image tensor to P's float32 channels-first
    normalized tensor. Affects every image-based policy (DP and ACT both needed
    this; 2-for-2 evidence)."""
    p_key: str
    b_key: str
    normalize: str = "div255"      # "div255" | "imagenet" | "none"
    from_layout: str = "HWC"       # "HWC" channels-last
    to_layout: str = "CHW"         # "CHW" channels-first


Mismatch = (
    KeyRemapMismatch | DimSliceMismatch | QuatToAxisangleMismatch
    | GripperInvertMismatch | DimPadMismatch | ImagePreprocessMismatch
)


class MapperUnsolvable(Exception):
    """Raised when a mismatch cannot be expressed by any current rule."""

    def __init__(self, message: str, diff_report: str = ""):
        super().__init__(message)
        self.diff_report = diff_report


# ---------- diff computation ----------

def _strip_leading_null(shape: Sequence[Any]) -> tuple[int, ...]:
    """Drop leading None/null dims (the batch/time dim is always implicit).

    Trailing None/null is treated as an unknown integer and kept as -1 so we
    don't accidentally treat (T, 7) as identical to (T, 6).
    """
    out = []
    leading = True
    for d in shape:
        if leading and d is None:
            continue
        leading = False
        out.append(-1 if d is None else int(d))
    return tuple(out)


def _kind_compatible(p_kind: str | None, b_kind: str | None) -> bool:
    if p_kind is None or b_kind is None:
        return False
    if p_kind == b_kind:
        return True
    # proprio_state on policy side is the catch-all for any concrete proprio_* on B
    if p_kind == "proprio_state" and b_kind in PROPRIO_KINDS:
        return True
    return False


def _match_keys(p_schema: dict, b_schema: dict) -> list[tuple[str, str]]:
    """Pair every P key with one B key. Strategy:

    1. Exact name match (greedy, first wins).
    2. Kind-hint match (greedy, first wins).

    Returns [(p_key, b_key), ...]. Raises MapperUnsolvable if any required P key
    cannot be paired."""
    pairs: list[tuple[str, str]] = []
    used_b: set[str] = set()

    # Pass 1 — exact names
    for p_key in p_schema:
        if p_key in b_schema and p_key not in used_b:
            pairs.append((p_key, p_key))
            used_b.add(p_key)

    # Pass 2 — kind hints
    for p_key in p_schema:
        if any(p == p_key for p, _ in pairs):
            continue
        p_kind = p_schema[p_key].get("kind")
        chosen = None
        for b_key, b_meta in b_schema.items():
            if b_key in used_b:
                continue
            if _kind_compatible(p_kind, b_meta.get("kind")):
                chosen = b_key
                break
        if chosen is None:
            raise MapperUnsolvable(
                f"no candidate B key for P key '{p_key}' (kind={p_kind!r})",
                diff_report=_format_diff(p_schema, b_schema, pairs),
            )
        pairs.append((p_key, chosen))
        used_b.add(chosen)

    return pairs


def _format_diff(p_schema: dict, b_schema: dict, pairs: list[tuple[str, str]]) -> str:
    lines = ["Mapper diff report:", "  P keys:"]
    for k, m in p_schema.items():
        lines.append(f"    {k}  shape={m.get('shape')}  kind={m.get('kind')}")
    lines.append("  B keys:")
    for k, m in b_schema.items():
        lines.append(f"    {k}  shape={m.get('shape')}  kind={m.get('kind')}")
    lines.append("  Resolved pairs:")
    for p, b in pairs:
        lines.append(f"    P[{p}]  <-  B[{b}]")
    return "\n".join(lines)


def compute_diff(
    p_batch_schema: dict,
    b_batch_schema: dict,
    p_gripper: dict | None = None,
    b_gripper: dict | None = None,
) -> list[Mismatch]:
    """Compute the ordered mismatch list to transform B records into P batches."""
    pairs = _match_keys(p_batch_schema, b_batch_schema)

    mismatches: list[Mismatch] = []

    for p_key, b_key in pairs:
        p_meta = p_batch_schema[p_key]
        b_meta = b_batch_schema[b_key]

        # 1. Key rename
        if p_key != b_key:
            mismatches.append(KeyRemapMismatch(b_key=b_key, p_key=p_key))

        # 2. Shape comparison
        p_trail = _strip_leading_null(p_meta["shape"])
        b_trail = _strip_leading_null(b_meta["shape"])

        if p_trail == b_trail:
            continue

        is_action = p_meta.get("kind") == "action" or b_meta.get("kind") == "action"

        # 2a. Quat → axisangle on actions. Last-dim differs by exactly 1, all
        # leading dims (chunk, etc.) match, and B's notes mention 'quat'.
        # Must be checked BEFORE the generic dim-slice rule so chunked
        # actions (P=[T,chunk,6] vs B=[T,chunk,7]) don't silently lose the w
        # component.
        if (
            is_action
            and len(p_trail) == len(b_trail) >= 1
            and p_trail[:-1] == b_trail[:-1]
            and b_trail[-1] - p_trail[-1] == 1
        ):
            b_notes = (b_meta.get("notes") or "").lower()
            if "quat" in b_notes:
                layout = "wxyz" if "wxyz" in b_notes else "xyzw"
                mismatches.append(QuatToAxisangleMismatch(
                    p_key=p_key, b_key=b_key, quat_layout=layout,
                ))
                continue

        # 2b. Trailing-dim slice (B has more, P needs first to_dim)
        if (
            len(p_trail) == len(b_trail)
            and p_trail[:-1] == b_trail[:-1]
            and b_trail[-1] > p_trail[-1] >= 1
        ):
            mismatches.append(DimSliceMismatch(
                p_key=p_key, b_key=b_key,
                from_dim=b_trail[-1], to_dim=p_trail[-1],
            ))
            continue

        # 2b'. Trailing-dim PAD (P has more, B needs zero-pad to P).
        # Mirror of 2b for the case where the policy's model architecture
        # hardcodes a larger trailing dim than the benchmark provides
        # (canonical example: ACT bimanual ALOHA model.action_dim=14 but
        # libero benchmark yields 7). Eliminates ACT-5 + ACT-6 from the
        # 2026-05-04 stress run.
        if (
            len(p_trail) == len(b_trail)
            and p_trail[:-1] == b_trail[:-1]
            and p_trail[-1] > b_trail[-1] >= 1
        ):
            mismatches.append(DimPadMismatch(
                p_key=p_key, b_key=b_key,
                from_dim=b_trail[-1], to_dim=p_trail[-1],
            ))
            continue

        # 2c. ImagePreprocess: image kinds, B uint8 (channels-last) vs P
        # float32 (channels-first). Eliminates DP-5 + ACT image-preprocess
        # from the 2026-05-04 runs.
        kind = p_meta.get("kind") or b_meta.get("kind")
        if (
            kind in IMAGE_KINDS
            and len(p_trail) == len(b_trail) >= 3
            and b_meta.get("dtype") == "uint8"
            and p_meta.get("dtype") in ("float32", "float16", "bfloat16")
            and b_trail[-1] == 3 and p_trail[-3] == 3
            and b_trail[-3] == p_trail[-2] and b_trail[-2] == p_trail[-1]
        ):
            mismatches.append(ImagePreprocessMismatch(
                p_key=p_key, b_key=b_key,
                normalize="div255", from_layout="HWC", to_layout="CHW",
            ))
            continue

        # 2d. Unsolvable
        if kind in IMAGE_KINDS:
            raise MapperUnsolvable(
                f"image dim mismatch on '{p_key}': {b_meta['shape']} -> {p_meta['shape']}; "
                f"resize/crop not auto-handled",
                diff_report=_format_diff(p_batch_schema, b_batch_schema, pairs),
            )
        raise MapperUnsolvable(
            f"unhandled shape mismatch on '{p_key}': "
            f"B {b_meta['shape']} -> P {p_meta['shape']}",
            diff_report=_format_diff(p_batch_schema, b_batch_schema, pairs),
        )

    # 3. Gripper invert
    if p_gripper and b_gripper:
        po = p_gripper.get("open")
        bo = b_gripper.get("open")
        pc = p_gripper.get("close")
        bc = b_gripper.get("close")
        if all(isinstance(v, (int, float)) for v in (po, bo, pc, bc)) and po != bo:
            action_pair = next(
                ((p, b) for p, b in pairs
                 if p_batch_schema[p].get("kind") == "action"),
                None,
            )
            if action_pair is not None:
                p_action_key, b_action_key = action_pair
                # Bug 5 fix: gripper index must match between P and B post-mapper.
                # If they differ, the mapper has no way to express the column move
                # plus the convention flip in one rule — abort with a clear msg.
                p_idx = p_gripper.get("index", -1)
                b_idx = b_gripper.get("index", p_idx)
                if p_idx != b_idx:
                    raise MapperUnsolvable(
                        f"gripper convention flip needed but index differs "
                        f"(P[{p_action_key}].gripper_index={p_idx} vs "
                        f"B[{b_action_key}].gripper_index={b_idx}); the mapper "
                        f"cannot move a column AND flip its convention in one rule. "
                        f"Update the policy or dataset spec so the gripper sits at "
                        f"the same column index, or pre-process the dataset.",
                        diff_report=_format_diff(p_batch_schema, b_batch_schema, pairs),
                    )
                mismatches.append(GripperInvertMismatch(
                    p_key=p_action_key, b_key=b_action_key,
                    gripper_index=p_idx,
                    b_open=float(bo), b_close=float(bc),
                    p_open=float(po), p_close=float(pc),
                ))

    return mismatches


# ---------- per-mismatch code rendering ----------

def render_key_remap(m: KeyRemapMismatch) -> str:
    return f'    out["{m.p_key}"] = record["{m.b_key}"]'


def render_dim_slice(m: DimSliceMismatch) -> str:
    return (
        f'    # dim slice {m.from_dim} -> {m.to_dim}\n'
        f'    out["{m.p_key}"] = out["{m.p_key}"][..., :{m.to_dim}]'
    )


def render_quat_to_axisangle(m: QuatToAxisangleMismatch) -> str:
    """Convert B record's action[..., 3:7] (xyz_quat layout) into P[..., 3:6] axisangle."""
    layout = m.quat_layout
    if layout == "xyzw":
        quat_expr = "_quat[..., :]"  # scipy expects xyzw by default
    else:  # wxyz
        quat_expr = "_quat[..., [1,2,3,0]]"
    return (
        f'    # quat({layout}) -> axisangle on {m.p_key}\n'
        f'    _xyz = out["{m.p_key}"][..., :3]\n'
        f'    _quat = out["{m.p_key}"][..., 3:7]\n'
        f'    _rotvec = Rotation.from_quat({quat_expr}).as_rotvec()\n'
        f'    out["{m.p_key}"] = np.concatenate([_xyz, _rotvec], axis=-1)'
    )


def render_gripper_invert(m: GripperInvertMismatch) -> str:
    """Emit `out[action][..., idx] = b_open + b_close - out[action][..., idx]` to flip convention."""
    constant = m.b_open + m.b_close
    return (
        f'    # gripper convention: B(open={m.b_open}, close={m.b_close}) -> '
        f'P(open={m.p_open}, close={m.p_close})\n'
        f'    out["{m.p_key}"][..., {m.gripper_index}] = '
        f'{constant} - out["{m.p_key}"][..., {m.gripper_index}]'
    )


def render_dim_pad(m: DimPadMismatch) -> str:
    """Emit zero-pad on trailing dim from from_dim → to_dim. Eliminates wrapper-level
    pad code for policies whose model architecture hardcodes a larger trailing dim
    than the benchmark provides (e.g. ACT 14-dim vs libero 7-dim)."""
    pad_amount = m.to_dim - m.from_dim
    return (
        f'    # dim pad {m.from_dim} -> {m.to_dim} (zero-fill {pad_amount} cols on last axis)\n'
        f'    _v = out["{m.p_key}"]\n'
        f'    _pad = torch.zeros(*_v.shape[:-1], {pad_amount}, dtype=_v.dtype, device=_v.device)\n'
        f'    out["{m.p_key}"] = torch.cat([_v, _pad], dim=-1)'
    )


def render_image_preprocess(m: ImagePreprocessMismatch) -> str:
    """Emit dtype-cast + axis-permute. Detects (..., H, W, 3) uint8 → (..., 3, H, W) float32.
    Two-for-two evidence (DP + ACT both needed this); now auto-rendered."""
    parts = [f'    # image preprocess on {m.p_key}: {m.from_layout} uint8 → {m.to_layout} float32 / {m.normalize}']
    parts.append(f'    _t = out["{m.p_key}"]')
    if m.normalize == "div255":
        parts.append(f'    _t = _t.float() / 255.0')
    elif m.normalize == "imagenet":
        parts.append(f'    _t = _t.float() / 255.0')
        parts.append(f'    _mean = torch.tensor([0.485, 0.456, 0.406], dtype=_t.dtype, device=_t.device)')
        parts.append(f'    _std = torch.tensor([0.229, 0.224, 0.225], dtype=_t.dtype, device=_t.device)')
        parts.append(f'    _t = (_t - _mean) / _std')
    if m.from_layout == "HWC" and m.to_layout == "CHW":
        # Generic permute: move last axis to position -3. Works for any leading dims.
        parts.append(f'    _perm = list(range(_t.ndim - 3)) + [_t.ndim - 1, _t.ndim - 3, _t.ndim - 2]')
        parts.append(f'    _t = _t.permute(*_perm).contiguous()')
    parts.append(f'    out["{m.p_key}"] = _t')
    return "\n".join(parts)


# ---------- full file rendering ----------

def render_full(
    p_batch_schema: dict,
    b_batch_schema: dict,
    p_gripper: dict | None = None,
    b_gripper: dict | None = None,
) -> str:
    """Render the entire `map_to_p_batch(record) -> dict` function as a Python source string."""
    mismatches = compute_diff(p_batch_schema, b_batch_schema, p_gripper, b_gripper)

    needs_numpy = any(isinstance(m, (QuatToAxisangleMismatch, GripperInvertMismatch))
                      for m in mismatches)
    needs_scipy = any(isinstance(m, QuatToAxisangleMismatch) for m in mismatches)
    needs_torch = any(isinstance(m, (DimPadMismatch, ImagePreprocessMismatch))
                      for m in mismatches)

    header_lines = []
    if needs_torch:
        header_lines.append("import torch")
    if needs_numpy:
        header_lines.append("import numpy as np")
    if needs_scipy:
        header_lines.append("from scipy.spatial.transform import Rotation")
    header = "\n".join(header_lines) + ("\n\n" if header_lines else "")

    body_lines = ["def map_to_p_batch(record):",
                  "    # Generated by scripts/train-generator/render_mapper.py",
                  "    out = {}"]

    # Pure passthrough — no mismatches at all
    if not mismatches:
        for k in p_batch_schema:
            body_lines.append(f'    out["{k}"] = record["{k}"]')
    else:
        # 1. Apply key remaps first; for any P key matched by exact-name (no remap), copy it directly
        remapped = {m.p_key: m.b_key for m in mismatches if isinstance(m, KeyRemapMismatch)}
        for p_key in p_batch_schema:
            if p_key in remapped:
                body_lines.append(f'    out["{p_key}"] = record["{remapped[p_key]}"]')
            else:
                body_lines.append(f'    out["{p_key}"] = record["{p_key}"]')

        # 2. Apply other transformations in declared order
        for m in mismatches:
            if isinstance(m, KeyRemapMismatch):
                continue
            if isinstance(m, DimSliceMismatch):
                body_lines.append(render_dim_slice(m))
            elif isinstance(m, QuatToAxisangleMismatch):
                body_lines.append(render_quat_to_axisangle(m))
            elif isinstance(m, GripperInvertMismatch):
                body_lines.append(render_gripper_invert(m))
            elif isinstance(m, DimPadMismatch):
                body_lines.append(render_dim_pad(m))
            elif isinstance(m, ImagePreprocessMismatch):
                body_lines.append(render_image_preprocess(m))

    body_lines.append("    return out")
    return header + "\n".join(body_lines) + "\n"


__all__ = [
    "KeyRemapMismatch", "DimSliceMismatch", "QuatToAxisangleMismatch",
    "GripperInvertMismatch", "DimPadMismatch", "ImagePreprocessMismatch",
    "MapperUnsolvable",
    "compute_diff",
    "render_key_remap", "render_dim_slice",
    "render_quat_to_axisangle", "render_gripper_invert",
    "render_dim_pad", "render_image_preprocess",
    "render_full",
]

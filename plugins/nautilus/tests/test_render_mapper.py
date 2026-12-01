"""Section B — render_mapper unit tests (no container)."""
from __future__ import annotations

import ast
import sys
import types
from pathlib import Path

import numpy as np
import pytest

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN_ROOT / "lib" / "train-generator"))

import render_mapper as rm  # noqa: E402


# ---------- compute_diff ----------

def test_compute_diff_identity():
    schema = {"obs.state": {"dtype": "float32", "shape": [None, 8], "kind": "proprio_state"},
              "actions":   {"dtype": "float32", "shape": [None, 7], "kind": "action"}}
    diffs = rm.compute_diff(schema, schema)
    assert diffs == []


def test_compute_diff_key_rename():
    p = {"obs/state": {"dtype": "float32", "shape": [None, 8], "kind": "proprio_state"},
         "actions":   {"dtype": "float32", "shape": [None, 7], "kind": "action"}}
    b = {"observation.state": {"dtype": "float32", "shape": [None, 8], "kind": "proprio_joint"},
         "action":            {"dtype": "float32", "shape": [None, 7], "kind": "action"}}
    diffs = rm.compute_diff(p, b)
    assert any(isinstance(m, rm.KeyRemapMismatch)
               and m.b_key == "observation.state" and m.p_key == "obs/state"
               for m in diffs)
    assert any(isinstance(m, rm.KeyRemapMismatch)
               and m.b_key == "action" and m.p_key == "actions"
               for m in diffs)


def test_compute_diff_dim_mismatch():
    p = {"actions": {"dtype": "float32", "shape": [None, 7], "kind": "action"}}
    b = {"actions": {"dtype": "float32", "shape": [None, 14], "kind": "action"}}
    diffs = rm.compute_diff(p, b)
    [m] = diffs
    assert isinstance(m, rm.DimSliceMismatch)
    assert m.from_dim == 14 and m.to_dim == 7


def test_compute_diff_quat_to_axisangle():
    p = {"actions": {"dtype": "float32", "shape": [None, 6], "kind": "action",
                     "notes": "xyz_axisangle"}}
    b = {"actions": {"dtype": "float32", "shape": [None, 7], "kind": "action",
                     "notes": "xyz_quat (xyzw)"}}
    diffs = rm.compute_diff(p, b)
    assert len(diffs) == 1
    assert isinstance(diffs[0], rm.QuatToAxisangleMismatch)
    assert diffs[0].quat_layout == "xyzw"


def test_compute_diff_quat_chunked_action():
    """Chunked actions (P=[T,chunk,6] vs B=[T,chunk,7] with quat notes)
    must emit Quat, not DimSlice."""
    p = {"actions": {"dtype": "float32", "shape": [None, 50, 6], "kind": "action",
                     "notes": "xyz_axisangle"}}
    b = {"actions": {"dtype": "float32", "shape": [None, 50, 7], "kind": "action",
                     "notes": "xyz_quat (xyzw)"}}
    diffs = rm.compute_diff(p, b)
    assert len(diffs) == 1, f"got {diffs}"
    assert isinstance(diffs[0], rm.QuatToAxisangleMismatch), \
        f"expected Quat, got {type(diffs[0]).__name__}"


def test_compute_diff_quat_wxyz_layout():
    p = {"actions": {"dtype": "float32", "shape": [None, 6], "kind": "action"}}
    b = {"actions": {"dtype": "float32", "shape": [None, 7], "kind": "action",
                     "notes": "xyz_quat (wxyz layout)"}}
    diffs = rm.compute_diff(p, b)
    assert isinstance(diffs[0], rm.QuatToAxisangleMismatch)
    assert diffs[0].quat_layout == "wxyz"


def test_compute_diff_gripper_invert():
    p = {"actions": {"dtype": "float32", "shape": [None, 7], "kind": "action"}}
    b = {"actions": {"dtype": "float32", "shape": [None, 7], "kind": "action"}}
    p_g = {"open": 1, "close": 0, "binary": True, "index": 6}
    b_g = {"open": 0, "close": 1, "binary": True, "index": 6}
    diffs = rm.compute_diff(p, b, p_gripper=p_g, b_gripper=b_g)
    assert len(diffs) == 1
    assert isinstance(diffs[0], rm.GripperInvertMismatch)
    assert diffs[0].gripper_index == 6
    assert diffs[0].b_open == 0 and diffs[0].p_open == 1


def test_compute_diff_gripper_index_mismatch_unsolvable():
    """If a gripper convention flip is needed BUT the index differs between P and B,
    the mapper must abort instead of silently flipping at the wrong column."""
    p = {"actions": {"dtype": "float32", "shape": [None, 7], "kind": "action"}}
    b = {"actions": {"dtype": "float32", "shape": [None, 7], "kind": "action"}}
    p_g = {"open": 1, "close": 0, "binary": True, "index": 6}
    b_g = {"open": 0, "close": 1, "binary": True, "index": 13}
    with pytest.raises(rm.MapperUnsolvable) as exc_info:
        rm.compute_diff(p, b, p_gripper=p_g, b_gripper=b_g)
    assert "gripper" in str(exc_info.value).lower()
    assert "index" in str(exc_info.value).lower()


def test_compute_diff_gripper_same_index_invert_works():
    """Same index, different convention → emits invert as before."""
    p = {"actions": {"dtype": "float32", "shape": [None, 7], "kind": "action"}}
    b = {"actions": {"dtype": "float32", "shape": [None, 7], "kind": "action"}}
    p_g = {"open": 1, "close": 0, "binary": True, "index": 6}
    b_g = {"open": 0, "close": 1, "binary": True, "index": 6}
    diffs = rm.compute_diff(p, b, p_gripper=p_g, b_gripper=b_g)
    assert any(isinstance(m, rm.GripperInvertMismatch) and m.gripper_index == 6 for m in diffs)


def test_compute_diff_proprio_state_matches_proprio_joint():
    """Policy uses the catch-all 'proprio_state', dataset uses fine-grained 'proprio_joint'.
    Mapper should pair them by kind compatibility rule."""
    p = {"obs.state": {"dtype": "float32", "shape": [None, 7], "kind": "proprio_state"}}
    b = {"obs.state": {"dtype": "float32", "shape": [None, 7], "kind": "proprio_joint"}}
    diffs = rm.compute_diff(p, b)
    assert diffs == []


# ---------- per-mismatch rendering ----------

def test_render_dim_slice_codegen():
    s = rm.render_dim_slice(rm.DimSliceMismatch(p_key="actions", b_key="actions",
                                                from_dim=14, to_dim=7))
    assert "[..., :7]" in s


def test_render_quat_codegen():
    s = rm.render_quat_to_axisangle(rm.QuatToAxisangleMismatch(
        p_key="actions", b_key="actions", quat_layout="xyzw"))
    assert "as_rotvec()" in s
    assert "Rotation" in s


def test_render_quat_wxyz_layout():
    s = rm.render_quat_to_axisangle(rm.QuatToAxisangleMismatch(
        p_key="actions", b_key="actions", quat_layout="wxyz"))
    assert "[1,2,3,0]" in s  # xyzw reorder


def test_render_gripper_codegen():
    s = rm.render_gripper_invert(rm.GripperInvertMismatch(
        p_key="actions", b_key="actions", gripper_index=6,
        b_open=0, b_close=1, p_open=1, p_close=0))
    assert "[..., 6]" in s
    assert "1.0 -" in s or "1 -" in s  # b_open + b_close = 1


# ---------- render_full ----------

def test_render_full_pure_passthrough():
    schema = {"obs.state": {"dtype": "float32", "shape": [None, 8], "kind": "proprio_state"},
              "actions":   {"dtype": "float32", "shape": [None, 7], "kind": "action"}}
    code = rm.render_full(schema, schema)
    assert "def map_to_p_batch(record):" in code
    assert 'out["obs.state"] = record["obs.state"]' in code
    assert 'out["actions"] = record["actions"]' in code
    # No transformations beyond passthrough
    assert "Rotation" not in code
    assert "import numpy" not in code
    ast.parse(code)


def test_render_full_compound():
    """Key remap + dim slice on the same key, syntax-valid."""
    p = {"actions": {"dtype": "float32", "shape": [None, 7], "kind": "action"}}
    b = {"action":  {"dtype": "float32", "shape": [None, 14], "kind": "action"}}
    code = rm.render_full(p, b)
    ast.parse(code)
    assert 'out["actions"] = record["action"]' in code
    assert "[..., :7]" in code


def test_render_full_with_gripper():
    p = {"actions": {"dtype": "float32", "shape": [None, 7], "kind": "action"}}
    b = {"actions": {"dtype": "float32", "shape": [None, 7], "kind": "action"}}
    code = rm.render_full(p, b,
                          p_gripper={"open": 1, "close": 0, "binary": True, "index": 6},
                          b_gripper={"open": 0, "close": 1, "binary": True, "index": 6})
    ast.parse(code)
    assert "import numpy" in code
    assert "[..., 6]" in code


def test_render_full_quat_imports_scipy():
    p = {"actions": {"dtype": "float32", "shape": [None, 6], "kind": "action"}}
    b = {"actions": {"dtype": "float32", "shape": [None, 7], "kind": "action",
                     "notes": "xyz_quat (xyzw)"}}
    code = rm.render_full(p, b)
    ast.parse(code)
    assert "from scipy.spatial.transform import Rotation" in code
    assert "import numpy as np" in code


def test_render_full_unsolvable_image():
    p = {"image": {"dtype": "uint8", "shape": [None, 224, 224, 3], "kind": "image_primary"}}
    b = {"image": {"dtype": "uint8", "shape": [None, 480, 640, 3], "kind": "image_primary"}}
    with pytest.raises(rm.MapperUnsolvable) as exc_info:
        rm.render_full(p, b)
    assert "image dim mismatch" in str(exc_info.value)
    assert "Mapper diff report" in exc_info.value.diff_report


def test_render_full_unsolvable_no_kind_match():
    """P needs a key with no candidate on B side."""
    p = {"obs.state":   {"dtype": "float32", "shape": [None, 8], "kind": "proprio_state"},
         "wrist_image": {"dtype": "uint8",   "shape": [None, 224, 224, 3], "kind": "image_wrist"}}
    b = {"obs.state":   {"dtype": "float32", "shape": [None, 8], "kind": "proprio_joint"}}
    with pytest.raises(rm.MapperUnsolvable):
        rm.render_full(p, b)


# ---------- DimPad ----------

def test_compute_diff_dim_pad_action():
    """P expects 14-dim action, B yields 7-dim → DimPad."""
    p = {"actions": {"dtype": "float32", "shape": [None, 14], "kind": "action"}}
    b = {"actions": {"dtype": "float32", "shape": [None, 7],  "kind": "action"}}
    diffs = rm.compute_diff(p, b)
    assert len(diffs) == 1
    assert isinstance(diffs[0], rm.DimPadMismatch)
    assert diffs[0].from_dim == 7 and diffs[0].to_dim == 14


def test_compute_diff_dim_pad_chunked():
    """Chunked action [T, chunk, 14] vs [T, chunk, 7] → DimPad."""
    p = {"actions": {"dtype": "float32", "shape": [None, 4, 14], "kind": "action"}}
    b = {"actions": {"dtype": "float32", "shape": [None, 4, 7],  "kind": "action"}}
    diffs = rm.compute_diff(p, b)
    assert len(diffs) == 1
    assert isinstance(diffs[0], rm.DimPadMismatch)


def test_compute_diff_dim_pad_qpos():
    """Same on proprio: P qpos 14-dim, B 7-dim → DimPad."""
    p = {"obs.qpos": {"dtype": "float32", "shape": [None, 14], "kind": "proprio_state"}}
    b = {"obs.qpos": {"dtype": "float32", "shape": [None, 7],  "kind": "proprio_joint"}}
    diffs = rm.compute_diff(p, b)
    assert any(isinstance(m, rm.DimPadMismatch) and m.from_dim == 7 and m.to_dim == 14
               for m in diffs)


def test_render_dim_pad_codegen():
    code = rm.render_dim_pad(rm.DimPadMismatch(p_key="actions", b_key="actions",
                                               from_dim=7, to_dim=14))
    assert "torch.zeros" in code
    assert "torch.cat" in code
    assert ", 7," in code  # pad amount = to - from = 7


def test_render_full_dim_pad_imports_torch():
    """DimPad in mapper means rendered file needs `import torch`."""
    p = {"actions": {"dtype": "float32", "shape": [None, 4, 14], "kind": "action"}}
    b = {"actions": {"dtype": "float32", "shape": [None, 4, 7],  "kind": "action"}}
    code = rm.render_full(p, b)
    ast.parse(code)
    assert "import torch" in code
    assert "torch.cat" in code


# ---------- ImagePreprocess ----------

def test_compute_diff_image_preprocess():
    """B uint8 channels-last vs P float32 channels-first."""
    p = {"obs.image": {"dtype": "float32", "shape": [None, 1, 3, 128, 128], "kind": "image_primary"}}
    b = {"obs.image": {"dtype": "uint8",   "shape": [None, 1, 128, 128, 3], "kind": "image_primary"}}
    diffs = rm.compute_diff(p, b)
    assert len(diffs) == 1
    assert isinstance(diffs[0], rm.ImagePreprocessMismatch)


def test_compute_diff_image_preprocess_no_chunk():
    """Same on (B, H, W, C) vs (B, C, H, W)."""
    p = {"obs.image": {"dtype": "float32", "shape": [None, 3, 224, 224], "kind": "image_primary"}}
    b = {"obs.image": {"dtype": "uint8",   "shape": [None, 224, 224, 3], "kind": "image_primary"}}
    diffs = rm.compute_diff(p, b)
    assert any(isinstance(m, rm.ImagePreprocessMismatch) for m in diffs)


def test_render_image_preprocess_codegen():
    code = rm.render_image_preprocess(rm.ImagePreprocessMismatch(
        p_key="obs.image", b_key="obs.image"))
    assert ".float() / 255.0" in code
    assert ".permute(" in code
    assert ".contiguous()" in code


def test_render_full_image_preprocess_torch():
    p = {"obs.image": {"dtype": "float32", "shape": [None, 1, 3, 128, 128], "kind": "image_primary"}}
    b = {"obs.image": {"dtype": "uint8",   "shape": [None, 1, 128, 128, 3], "kind": "image_primary"}}
    code = rm.render_full(p, b)
    ast.parse(code)
    assert "import torch" in code
    assert ".float() / 255.0" in code


# ---------- combined DimPad + ImagePreprocess (ACT × libero) ----------

def test_render_full_act_libero_combined():
    """ACT × libero from real run: both DimPad (action 14<-7, qpos 14<-7) and
    ImagePreprocess (uint8 HWC -> float32 CHW) on multiple cams."""
    p = {
        "obs.agentview_rgb":   {"dtype": "float32", "shape": [None, 1, 3, 128, 128], "kind": "image_primary"},
        "obs.eye_in_hand_rgb": {"dtype": "float32", "shape": [None, 1, 3, 128, 128], "kind": "image_wrist"},
        "obs.qpos":            {"dtype": "float32", "shape": [None, 1, 14],          "kind": "proprio_state"},
        "actions":             {"dtype": "float32", "shape": [None, 4, 14],          "kind": "action"},
    }
    b = {
        "obs.agentview_rgb":   {"dtype": "uint8",   "shape": [None, 1, 128, 128, 3], "kind": "image_primary"},
        "obs.eye_in_hand_rgb": {"dtype": "uint8",   "shape": [None, 1, 128, 128, 3], "kind": "image_wrist"},
        "obs.qpos":            {"dtype": "float32", "shape": [None, 1, 7],           "kind": "proprio_joint"},
        "actions":             {"dtype": "float32", "shape": [None, 4, 7],           "kind": "action"},
    }
    diffs = rm.compute_diff(p, b)
    n_pad = sum(1 for m in diffs if isinstance(m, rm.DimPadMismatch))
    n_img = sum(1 for m in diffs if isinstance(m, rm.ImagePreprocessMismatch))
    assert n_pad == 2, f"expected 2 DimPad (qpos+actions), got {n_pad}"
    assert n_img == 2, f"expected 2 ImagePreprocess (2 cams), got {n_img}"
    code = rm.render_full(p, b)
    ast.parse(code)
    assert "import torch" in code
    assert "torch.cat" in code  # DimPad
    assert "_t.float() / 255.0" in code  # ImagePreprocess


# ---------- the rendered mapper, executed ----------

def _map(p, b, record, **grippers):
    ns: dict = {}
    exec(rm.render_full(p, b, **grippers), ns)
    return ns["map_to_p_batch"](record)


@pytest.mark.parametrize("lead", [(), (5,), (2, 5)])
def test_quat_conversion_keeps_the_columns_after_the_rotation(lead, monkeypatch):
    """xyz + quat + gripper (8) -> xyz + rotvec + gripper (7), in the input's dtype."""
    class Rotation:
        @classmethod
        def from_quat(cls, q):
            assert q.ndim == 2 and q.shape[1] == 4
            return cls()

        def as_rotvec(self):
            return np.tile([0.1, 0.2, 0.3], (int(np.prod(lead)), 1))

    for name in ("scipy", "scipy.spatial"):
        monkeypatch.setitem(sys.modules, name, types.ModuleType(name))
    monkeypatch.setitem(sys.modules, "scipy.spatial.transform", types.SimpleNamespace(Rotation=Rotation))
    p = {"actions": {"dtype": "float32", "shape": [None, *lead, 7], "kind": "action"}}
    b = {"actions": {"dtype": "float32", "shape": [None, *lead, 8], "kind": "action", "notes": "xyz quat gripper"}}
    raw = np.tile(np.array([1, 2, 3, 0, 0, 0, 1, 9], np.float32), (*lead, 1))
    out = _map(p, b, {"actions": raw})["actions"]
    assert out.shape == (*lead, 7)
    assert out.dtype == np.float32
    np.testing.assert_allclose(out[..., :], np.broadcast_to([1, 2, 3, 0.1, 0.2, 0.3, 9], out.shape), rtol=1e-6)


ACTION7 = {"actions": {"dtype": "float32", "shape": [None, 7], "kind": "action"}}


@pytest.mark.parametrize("b_open, b_close, p_open, p_close", [
    (0, 1, 1, 0), (1, -1, -1, 1),       # a reflection
    (1, 0, -1, 1), (0, 1, -1, 1),       # a range change, with and without a flip
    (1, 0, 1, -1), (0.08, 0.0, 1, 0),   # only one end differs
])
def test_raw_open_and_close_become_the_policys(b_open, b_close, p_open, p_close):
    for raw, expected in ((b_open, p_open), (b_close, p_close)):
        record = {"actions": np.full(7, raw, np.float32)}
        out = _map(ACTION7, ACTION7, record,
                   p_gripper={"open": p_open, "close": p_close, "index": 6},
                   b_gripper={"open": b_open, "close": b_close, "index": 6})["actions"]
        assert out[6] == pytest.approx(expected)
        np.testing.assert_array_equal(out[:6], np.full(6, raw, np.float32))


def test_a_dataset_gripper_with_one_value_for_both_ends_is_unsolvable():
    with pytest.raises(rm.MapperUnsolvable, match="gripper"):
        rm.compute_diff(ACTION7, ACTION7, p_gripper={"open": 1, "close": 0},
                        b_gripper={"open": 0, "close": 0})


@pytest.mark.parametrize("p_dim, p_idx, b_dim, b_idx, notes, column", [
    (14, -1, 7, -1, "", None),          # padded: the last columns are not the same one
    (7, -1, 14, -1, "", None),          # sliced: likewise
    (7, -1, 7, 6, "", -1),              # two spellings of one column
    (7, -1, 8, -1, "xyz quat", -1),     # the conversion moves column 7 to 6
    (7, 6, 8, 7, "xyz quat", 6),
    (7, 6, 8, 6, "xyz quat", None),     # column 6 is part of the quaternion
    (14, 13, 7, None, "", None),        # B's index defaults to P's, where B has no column
    (8, 7, 7, 7, "", None),
    (7, 7, 8, 7, "", None),             # sliced off
])
def test_gripper_columns_are_compared_where_they_land(p_dim, p_idx, b_dim, b_idx, notes, column):
    p = {"actions": {"dtype": "float32", "shape": [None, p_dim], "kind": "action"}}
    b = {"actions": {"dtype": "float32", "shape": [None, b_dim], "kind": "action", "notes": notes}}
    grippers = {"p_gripper": {"open": 1, "close": 0, "index": p_idx},
                "b_gripper": {"open": 0, "close": 1, **({} if b_idx is None else {"index": b_idx})}}
    if column is None:
        with pytest.raises(rm.MapperUnsolvable, match="index"):
            rm.compute_diff(p, b, **grippers)
    else:
        assert rm.compute_diff(p, b, **grippers)[-1].gripper_index == column


def test_a_nested_batch_is_rebuilt_from_its_dotted_keys():
    schema = {"obs.image": {"dtype": "uint8", "shape": [None, 2]},
              "obs.state": {"dtype": "float32", "shape": [None, 2]},
              "action": {"dtype": "float32", "shape": [None, 2]}}
    record = {k: i for i, k in enumerate(schema)}
    ns: dict = {}
    exec(rm.render_full(schema, schema, nested=True), ns)
    assert ns["map_to_p_batch"](record) == {"obs": {"image": 0, "state": 1}, "action": 2}
    exec(rm.render_full(schema, schema), ns)
    assert ns["map_to_p_batch"](record) == record

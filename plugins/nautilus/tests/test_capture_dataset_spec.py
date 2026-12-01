"""Section D — capture_dataset_spec tests (schema_version 2 / bind-mount).

Unit tier: no docker, no images. Tests the host-side h5py probe + the lerobot
container-side helpers (mocked subprocess).
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import types
from pathlib import Path
from unittest.mock import patch

import jsonschema
import numpy as np
import pytest

from cli_helpers import run_cli

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN_ROOT / "lib" / "train-generator"))

import capture_dataset_spec as cds  # noqa: E402
import render_train_script as rts  # noqa: E402


# =================== unit tier — schema inference helpers ===================

def test_infer_batch_schema_simple_dict():
    record = {"a": np.zeros((2, 7), dtype=np.float32),
              "b": np.zeros((2, 128, 128, 3), dtype=np.uint8)}
    schema = cds.infer_batch_schema(record)
    assert schema["a"] == {"dtype": "float32", "shape": [None, 2, 7]}
    assert schema["b"] == {"dtype": "uint8", "shape": [None, 2, 128, 128, 3]}


def test_infer_batch_schema_nested_dict():
    record = {"obs": {"agent": {"qpos": np.zeros((9,), dtype=np.float32)}}}
    schema = cds.infer_batch_schema(record)
    assert "obs.agent.qpos" in schema


def test_infer_batch_schema_torch_tensor():
    torch = pytest.importorskip("torch")
    record = {"x": torch.zeros((4, 8), dtype=torch.float32)}
    schema = cds.infer_batch_schema(record)
    assert schema["x"]["dtype"] == "float32"


def test_write_spec_idempotent(tmp_path):
    spec = {"name": "foo", "schema_version": 2}
    p = tmp_path / "foo.json"
    assert cds.write_spec(spec, p) is True
    assert p.exists()
    assert cds.write_spec({"name": "different"}, p) is False
    assert json.loads(p.read_text())["name"] == "foo"
    assert cds.write_spec({"name": "different"}, p, force=True) is True
    assert json.loads(p.read_text())["name"] == "different"


# =================== unit tier — host-side h5py probe ===================

def _write_robomimic_hdf5(host_root: Path) -> Path:
    """Synthesize a minimal libero-style HDF5 file under host_root."""
    h5py = pytest.importorskip("h5py")
    host_root.mkdir(parents=True, exist_ok=True)
    fn = host_root / "demo.hdf5"
    with h5py.File(fn, "w") as f:
        for demo_id in ("demo_0", "demo_1"):
            grp = f.create_group(f"data/{demo_id}")
            grp.create_dataset("actions", data=np.zeros((20, 7), dtype=np.float32))
            obs = grp.create_group("obs")
            obs.create_dataset("agentview_rgb", data=np.zeros((20, 128, 128, 3), dtype=np.uint8))
            obs.create_dataset("ee_pos", data=np.zeros((20, 3), dtype=np.float32))
    return fn


def test_probe_hdf5_robomimic(tmp_path):
    pytest.importorskip("h5py")
    _write_robomimic_hdf5(tmp_path / "ds")
    probe = cds.probe_hdf5_schema(
        host_root=str(tmp_path / "ds"),
        hdf5_glob="*.hdf5",
        data_key="data",
        obs_keys=["agentview_rgb", "ee_pos"],
        action_key="actions",
    )
    assert "batch_schema" in probe
    assert "obs.agentview_rgb" in probe["batch_schema"]
    assert probe["batch_schema"]["obs.agentview_rgb"]["dtype"] == "uint8"
    assert probe["batch_schema"]["obs.agentview_rgb"]["shape"] == [None, 20, 128, 128, 3]
    assert probe["batch_schema"]["obs.ee_pos"]["shape"] == [None, 20, 3]
    assert probe["batch_schema"]["actions"]["shape"] == [None, 20, 7]


def test_probe_hdf5_no_files(tmp_path):
    pytest.importorskip("h5py")
    with pytest.raises(cds.LoaderInstantiationError, match="no HDF5 files"):
        cds.probe_hdf5_schema(
            host_root=str(tmp_path / "empty"),
            hdf5_glob="*.hdf5",
            data_key="data",
            obs_keys=["x"],
            action_key="actions",
        )


def test_probe_hdf5_missing_data_key(tmp_path):
    h5py = pytest.importorskip("h5py")
    (tmp_path / "ds").mkdir()
    with h5py.File(tmp_path / "ds" / "wrong.hdf5", "w") as f:
        f.create_dataset("not_data", data=np.zeros((1,)))
    with pytest.raises(cds.LoaderInstantiationError, match="missing"):
        cds.probe_hdf5_schema(
            host_root=str(tmp_path / "ds"),
            hdf5_glob="*.hdf5",
            data_key="data",
            obs_keys=["x"],
            action_key="actions",
        )


def test_probe_hdf5_custom_paths(tmp_path):
    h5py = pytest.importorskip("h5py")
    (tmp_path / "ds").mkdir()
    with h5py.File(tmp_path / "ds" / "x.hdf5", "w") as f:
        grp = f.create_group("trajs/0")
        grp.create_dataset("act", data=np.zeros((10, 6), dtype=np.float32))
        grp.create_dataset("img", data=np.zeros((10, 64, 64, 3), dtype=np.uint8))
    probe = cds.probe_hdf5_schema(
        host_root=str(tmp_path / "ds"),
        hdf5_glob="*.hdf5",
        data_key="",
        obs_keys=["img"],
        action_key="act",
        record_paths=["trajs/0"],
    )
    assert probe["batch_schema"]["obs.img"]["shape"] == [None, 10, 64, 64, 3]
    assert probe["batch_schema"]["actions"]["shape"] == [None, 10, 6]


@pytest.mark.parametrize("obs_key, action_key", [("absent", "act"), ("img", "absent")])
def test_probe_hdf5_custom_missing_key(tmp_path, obs_key, action_key):
    h5py = pytest.importorskip("h5py")
    with h5py.File(tmp_path / "x.hdf5", "w") as f:
        f["trajs/0/act"] = np.zeros((10, 6))
        f["trajs/0/img"] = np.zeros((10, 8, 8, 3), np.uint8)
    with pytest.raises(cds.LoaderInstantiationError, match="absent"):
        cds.probe_hdf5_schema(
            host_root=str(tmp_path), hdf5_glob="*.hdf5", data_key="",
            obs_keys=[obs_key], action_key=action_key, record_paths=["trajs/0"],
        )


@pytest.mark.parametrize("fmt, options", [
    ("robomimic_hdf5", {"obs_keys": ["img", "pos"]}),
    ("robomimic_hdf5", {"obs_keys": ["img", "pos"], "horizon": 8, "n_obs_steps": 2}),
    ("custom_hdf5", {"record_paths": ["data/demo_0/obs"], "obs_keys": ["img", "pos"], "action_key": "pos"}),
])
def test_captured_schema_is_what_the_rendered_reader_yields(tmp_path, monkeypatch, fmt, options):
    h5py = pytest.importorskip("h5py")
    with h5py.File(tmp_path / "demo.hdf5", "w") as f:
        f["data/demo_0/actions"] = np.zeros((20, 7), np.float64)
        f["data/demo_0/obs/img"] = np.zeros((20, 8, 8, 3), np.uint8)
        f["data/demo_0/obs/pos"] = np.zeros((20, 3), np.float64)
    out = cds.capture(
        name="d", source="benchmark-native", format=fmt, linked_benchmark=None,
        url="x", download_cmd="x", host_root=str(tmp_path), mount_point=str(tmp_path),
        loader_options=options, captured_via="t", out_path=tmp_path / "spec.json",
    )

    data = types.SimpleNamespace(Dataset=object)
    for name, module in {"torch": types.SimpleNamespace(from_numpy=lambda a: a),
                         "torch.utils": types.SimpleNamespace(data=data),
                         "torch.utils.data": data}.items():
        monkeypatch.setitem(sys.modules, name, module)
    code = rts.select_reader_snippet(fmt).read_text()
    for key, value in rts._reader_substitutions(fmt, str(tmp_path), options).items():
        code = code.replace("{{" + key + "}}", value)
    ns: dict = {}
    exec(code, ns)
    record = ns["_build_raw_loader"]()[5 if fmt == "robomimic_hdf5" else 0]
    assert json.loads(out.read_text())["batch_schema"] == cds.infer_batch_schema(record)


# =================== unit tier — host_root path expansion ===================

def test_expand_host_root_tilde(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    out = cds._expand_host_root("~/data/x")
    assert str(out) == str(tmp_path / "data/x")


def test_expand_host_root_envvar(tmp_path, monkeypatch):
    monkeypatch.setenv("FOO", str(tmp_path))
    out = cds._expand_host_root("$FOO/x")
    assert str(out) == str(tmp_path / "x")


# =================== unit tier — lerobot helpers (mocked subprocess) ===================

def test_get_container_python_version_parses():
    fake = subprocess.CompletedProcess(args=[], returncode=0,
                                       stdout='{"version": [3, 12, 5]}\n', stderr="")
    with patch.object(subprocess, "run", return_value=fake):
        assert cds.get_container_python_version("c") == (3, 12, 5)


def test_assert_python_compatible_old_raises():
    fake = subprocess.CompletedProcess(args=[], returncode=0,
                                       stdout='{"version": [3, 8, 20]}\n', stderr="")
    with patch.object(subprocess, "run", return_value=fake):
        with pytest.raises(cds.IncompatiblePythonError) as exc_info:
            cds.assert_python_compatible_for_lerobot("c")
        msg = str(exc_info.value)
        assert "3.8" in msg
        assert "3.12" in msg


def test_assert_python_compatible_ok():
    fake = subprocess.CompletedProcess(args=[], returncode=0,
                                       stdout='{"version": [3, 12, 0]}\n', stderr="")
    with patch.object(subprocess, "run", return_value=fake):
        cds.assert_python_compatible_for_lerobot("c")


def test_is_module_importable_true():
    fake = subprocess.CompletedProcess(args=[], returncode=0,
                                       stdout='{"installed": true}\n', stderr="")
    with patch.object(subprocess, "run", return_value=fake):
        assert cds.is_module_importable("c", "lerobot") is True


def test_is_module_importable_false_on_nonzero():
    fake = subprocess.CompletedProcess(args=[], returncode=1, stdout="", stderr="docker error")
    with patch.object(subprocess, "run", return_value=fake):
        assert cds.is_module_importable("c", "lerobot") is False


def test_ensure_lerobot_already_installed_skips_install():
    fake = subprocess.CompletedProcess(args=[], returncode=0,
                                       stdout='{"installed": true}\n', stderr="")
    with patch.object(subprocess, "run", return_value=fake) as mock_run:
        cds.ensure_lerobot_installed("c")
        assert mock_run.call_count == 1


def test_ensure_lerobot_install_succeeds_via_uv():
    not_installed = subprocess.CompletedProcess(args=[], returncode=0,
                                                stdout='{"installed": false}\n', stderr="")
    install_ok = subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr="")
    installed = subprocess.CompletedProcess(args=[], returncode=0,
                                            stdout='{"installed": true}\n', stderr="")
    with patch.object(subprocess, "run",
                      side_effect=[not_installed, install_ok, installed]):
        cds.ensure_lerobot_installed("c")


def test_instantiate_lerobot_failure_propagates():
    fake = subprocess.CompletedProcess(args=[], returncode=2,
                                       stdout='{"error": "ValueError: bad repo"}\n', stderr="")
    with patch.object(subprocess, "run", return_value=fake):
        with pytest.raises(cds.LoaderInstantiationError, match="bad repo"):
            cds.instantiate_lerobot_in_container("c", "lerobot/x")


def test_instantiate_lerobot_success():
    fake = subprocess.CompletedProcess(args=[], returncode=0,
        stdout='{"batch_schema": {"action": {"dtype": "float32", "shape": [null, 7]}}}\n',
        stderr="")
    with patch.object(subprocess, "run", return_value=fake):
        out = cds.instantiate_lerobot_in_container("c", "lerobot/x")
        assert out["batch_schema"]["action"]["dtype"] == "float32"


def test_lerobot_probe_names_every_array_in_the_real_record(tmp_path):
    pkg = tmp_path / "lerobot/datasets"
    pkg.mkdir(parents=True)
    (pkg / "lerobot_dataset.py").write_text(
        "import numpy as np\n"
        "class LeRobotDataset:\n"
        "    def __init__(self, repo_id): pass\n"
        "    def __getitem__(self, i):\n"
        "        return {'observation.state': np.zeros(8, 'float32'),\n"
        "                'observation': {'image': np.zeros((3, 4, 4), 'float32')}, 'task': 'x'}\n")
    real_run = subprocess.run
    with patch.object(subprocess, "run", side_effect=lambda cmd, **kw: real_run(
            [sys.executable, *cmd[5:]], cwd=tmp_path, **kw)):
        probe = cds.instantiate_lerobot_in_container("c", "lerobot/x")
    assert probe["batch_schema"] == {
        "observation.state": {"dtype": "float32", "shape": [None, 8]},
        "observation.image": {"dtype": "float32", "shape": [None, 3, 4, 4]},
        "task": {"dtype": "str", "shape": []},
    }


# =================== unit tier — capture() top-level orchestration ===================

def test_capture_unknown_source_aborts():
    with pytest.raises(ValueError, match="unknown source"):
        cds.capture(
            name="x", source="kaggle", format="robomimic_hdf5",
            linked_benchmark=None, url="x", download_cmd="x",
            host_root="/data", mount_point="/data",
            loader_options={}, captured_via="t",
            out_path=Path("/tmp/never.json"),
        )


def test_capture_unknown_format_aborts():
    with pytest.raises(ValueError, match="unknown format"):
        cds.capture(
            name="x", source="benchmark-native", format="tfds",
            linked_benchmark="b", url="x", download_cmd="x",
            host_root="/data", mount_point="/data",
            loader_options={}, captured_via="t",
            out_path=Path("/tmp/never.json"),
        )


def test_capture_lerobot_requires_container():
    with pytest.raises(ValueError, match="container"):
        cds.capture(
            name="x", source="lerobot-hf", format="lerobot_hf",
            linked_benchmark=None, url="x", download_cmd="x",
            host_root="~/x", mount_point="/x",
            loader_options={"repo_id": "lerobot/y"}, captured_via="t",
            out_path=Path("/tmp/never.json"),
        )


def test_capture_skips_when_spec_exists(tmp_path):
    out = tmp_path / "existing.json"
    out.write_text('{"already": "there"}')
    result = cds.capture(
        name="existing", source="lerobot-hf", format="lerobot_hf",
        linked_benchmark=None, url="x", download_cmd="x",
        host_root="~/x", mount_point="/x",
        loader_options={"repo_id": "lerobot/x"}, captured_via="t",
        out_path=out,
    )
    assert result == out


def test_capture_robomimic_hdf5_e2e(tmp_path):
    pytest.importorskip("h5py")
    _write_robomimic_hdf5(tmp_path / "ds")
    out = tmp_path / "out.json"
    cds.capture(
        name="libero-train", source="benchmark-native", format="robomimic_hdf5",
        linked_benchmark=None,
        url="https://example.com",
        download_cmd="echo skip",
        host_root=str(tmp_path / "ds"),
        mount_point="/data/libero",
        loader_options={
            "hdf5_glob": "*.hdf5", "data_key": "data",
            "obs_keys": ["agentview_rgb", "ee_pos"],
            "action_key": "actions",
        },
        captured_via="test",
        out_path=out,
    )
    spec = json.loads(out.read_text())
    assert spec["schema_version"] == 2
    assert spec["format"] == "robomimic_hdf5"
    assert spec["host_root"] == str(tmp_path / "ds")
    assert spec["mount_point"] == "/data/libero"
    assert "obs.agentview_rgb" in spec["batch_schema"]


def test_capture_benchmark_native_inlines_gripper(tmp_path, monkeypatch):
    pytest.importorskip("h5py")
    _write_robomimic_hdf5(tmp_path / "ds")
    bench_dir = tmp_path / "benchmarks"
    bench_dir.mkdir()
    (bench_dir / "libero.json").write_text(json.dumps({
        "benchmark_name": "libero",
        "action": {
            "space": "osc_pose_delta", "dim": 7,
            "gripper": {"open": 1, "close": 0, "binary": False, "index": 6},
        },
    }))
    monkeypatch.setattr(cds, "BENCHMARKS_DIR", bench_dir)

    out = tmp_path / "out.json"
    cds.capture(
        name="libero-train", source="benchmark-native", format="robomimic_hdf5",
        linked_benchmark="libero",
        url="x", download_cmd="x",
        host_root=str(tmp_path / "ds"),
        mount_point="/data/libero",
        loader_options={"hdf5_glob": "*.hdf5", "data_key": "data",
                        "obs_keys": ["ee_pos"], "action_key": "actions"},
        captured_via="t", out_path=out,
    )
    spec = json.loads(out.read_text())
    assert spec["gripper_convention"]["open"] == 1


def test_lookup_benchmark_gripper_convention_present(tmp_path, monkeypatch):
    fake_bench_dir = tmp_path / "benchmarks"
    fake_bench_dir.mkdir()
    (fake_bench_dir / "libero.json").write_text(json.dumps({
        "benchmark_name": "libero",
        "action": {
            "space": "osc_pose_delta", "dim": 7,
            "gripper": {"open": 1, "close": 0, "binary": False, "index": 6},
        },
    }))
    monkeypatch.setattr(cds, "BENCHMARKS_DIR", fake_bench_dir)
    g = cds.lookup_benchmark_gripper_convention("libero")
    assert g == {"open": 1, "close": 0, "binary": False, "index": 6}


@pytest.mark.parametrize("path", sorted(cds.BENCHMARKS_DIR.glob("[a-z]*.json")), ids=lambda p: p.stem)
def test_every_registered_benchmark_gives_its_gripper(path, dataset_schema_path):
    gripper = json.loads(path.read_text())["action"]["gripper"]
    expected = {k: v for k, v in gripper.items() if v is not None} or None
    found = cds.lookup_benchmark_gripper_convention(path.stem)
    assert found == expected
    schema = json.loads(dataset_schema_path.read_text())["properties"]["gripper_convention"]
    jsonschema.validate(found or {}, schema)


def test_the_cli_says_when_it_kept_an_existing_spec(tmp_path):
    out = tmp_path / "spec.json"
    out.write_text("{}")
    proc = run_cli("lib/train-generator/capture_dataset_spec.py",
                   "--name", "d", "--source", "benchmark-native", "--format", "robomimic_hdf5",
                   "--url", "x", "--download-cmd", "x", "--host-root", tmp_path,
                   "--mount-point", "/d", "--loader-options", "{}", "--captured-via", "t",
                   "--out", out)
    assert proc.returncode == 0
    assert out.read_text() == "{}"
    assert "wrote" not in proc.stdout and "--force" in proc.stdout


def test_lookup_benchmark_gripper_convention_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(cds, "BENCHMARKS_DIR", tmp_path)
    assert cds.lookup_benchmark_gripper_convention("nonexistent") is None

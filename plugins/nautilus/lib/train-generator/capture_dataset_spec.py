#!/usr/bin/env python3
"""Capture a dataset spec for /nautilus:train (schema_version 2).

Two modes (selected by `format`):

  robomimic_hdf5 / custom_hdf5 — host-side h5py probe. The dataset directory
    lives on the host at `host_root` and is bind-mounted into the policy
    container at `mount_point`. Capture reads the HDF5 schema directly with
    h5py — no docker exec, no benchmark-package import.

  lerobot_hf — container-side probe of the official LeRobotDataset class.
    Requires python >= 3.12 + `lerobot` installed in the policy container.

Public surface:
    infer_batch_schema(record) -> dict
    write_spec(spec, path, *, force=False) -> bool
    probe_hdf5_schema(host_root, hdf5_glob, data_key, obs_keys, action_key) -> dict
    instantiate_lerobot_in_container(container, repo_id) -> dict
    assert_python_compatible_for_lerobot(container) -> None
    ensure_lerobot_installed(container) -> None
    lookup_benchmark_gripper_convention(name) -> dict | None
    capture(...) -> Path
    LoaderInstantiationError, IncompatiblePythonError
"""
from __future__ import annotations

import json
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping


PLUGIN_ROOT = Path(__file__).resolve().parents[2]
DATASETS_DIR = PLUGIN_ROOT / "mcp/nautilus/specs/datasets"
SCHEMA_PATH = DATASETS_DIR / "_schema.json"
BENCHMARKS_DIR = PLUGIN_ROOT / "mcp/nautilus/specs/benchmarks"
SCHEMA_VERSION = 2


# lerobot >= 0.5.0 needs Python >= 3.12. Older lerobot is unmaintained.
LEROBOT_MIN_PYTHON = (3, 12)


class LoaderInstantiationError(RuntimeError):
    """Loader could not be constructed (host-side h5py or container-side lerobot)."""


class IncompatiblePythonError(RuntimeError):
    """Container python version cannot satisfy the lerobot requirement."""


def lookup_benchmark_gripper_convention(benchmark_name: str) -> dict | None:
    bench_path = BENCHMARKS_DIR / f"{benchmark_name}.json"
    if not bench_path.exists():
        return None
    try:
        bench = json.loads(bench_path.read_text())
    except (json.JSONDecodeError, OSError):
        return None
    return (bench.get("action_spec") or {}).get("gripper_convention")


# ---------- batch_schema inference (shared) ----------

def _flatten(record: Any, prefix: str = "") -> list[tuple[str, Any]]:
    if isinstance(record, Mapping):
        out = []
        for k, v in record.items():
            key = f"{prefix}.{k}" if prefix else str(k)
            out.extend(_flatten(v, key))
        return out
    return [(prefix, record)]


def _dtype_str(value: Any) -> str:
    np_dtype = getattr(value, "dtype", None)
    if np_dtype is not None:
        return str(np_dtype).replace("torch.", "")
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, int):
        return "int64"
    if isinstance(value, float):
        return "float32"
    if isinstance(value, str):
        return "str"
    return "<UNKNOWN>"


def _shape_with_null_lead(value: Any) -> list:
    shape = getattr(value, "shape", None)
    if shape is None:
        return []
    trail = list(shape)
    return [None] + trail if trail else []


def infer_batch_schema(record: Mapping[str, Any]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for key, value in _flatten(record):
        if not key:
            continue
        out[key] = {"dtype": _dtype_str(value), "shape": _shape_with_null_lead(value)}
    return out


def write_spec(spec: dict, path: Path, *, force: bool = False) -> bool:
    path = Path(path)
    if path.exists() and not force:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(spec, indent=2) + "\n")
    tmp.rename(path)
    return True


# ---------- host-side h5py probe (robomimic_hdf5 / custom_hdf5) ----------

def _expand_host_root(host_root: str) -> Path:
    """Resolve ~ and $VAR in host_root."""
    return Path(os.path.expandvars(os.path.expanduser(host_root))).resolve()


def probe_hdf5_schema(
    *,
    host_root: str,
    hdf5_glob: str,
    data_key: str,
    obs_keys: list[str],
    action_key: str,
    record_paths: list[str] | None = None,
) -> dict:
    """Read the FIRST matching HDF5 file's schema with h5py.

    For robomimic_hdf5: walks data_key/<first demo>/<obs_keys + action_key>.
    For custom_hdf5: caller passes record_paths instead; reads first match.
    Returns {batch_schema: {...}}.
    Raises LoaderInstantiationError on missing file / key.
    """
    import glob as _glob
    try:
        import h5py  # noqa: F401  (deferred import — host needs it)
    except ImportError as e:
        raise LoaderInstantiationError(
            f"h5py not installed on host; install it (`pip install h5py`) before "
            f"running capture: {e}"
        )
    import h5py

    root = _expand_host_root(host_root)
    files = sorted(_glob.glob(f"{root}/{hdf5_glob}"))
    if not files:
        raise LoaderInstantiationError(
            f"no HDF5 files matched {root}/{hdf5_glob} on host"
        )

    schema: dict[str, dict] = {}
    with h5py.File(files[0], "r") as f:
        if record_paths is not None:
            # custom_hdf5: caller-supplied group paths
            grp_path = next((rp for rp in record_paths if rp in f), None)
            if grp_path is None:
                raise LoaderInstantiationError(
                    f"none of {record_paths} found in {files[0]}"
                )
            grp = f[grp_path]
            for key in obs_keys:
                arr = grp[key]
                schema[f"obs.{key}"] = {
                    "dtype": str(arr.dtype),
                    "shape": [None] + list(arr.shape),
                }
            actions = grp[action_key]
            schema["actions"] = {
                "dtype": str(actions.dtype),
                "shape": [None] + list(actions.shape),
            }
        else:
            # robomimic_hdf5: data_key/<first_demo>/...
            if data_key not in f:
                raise LoaderInstantiationError(
                    f"top-level group '{data_key}' missing in {files[0]}"
                )
            top = f[data_key]
            demos = sorted(top.keys())
            if not demos:
                raise LoaderInstantiationError(
                    f"no demos under {data_key} in {files[0]}"
                )
            grp = top[demos[0]]
            for key in obs_keys:
                obs_path = f"obs/{key}"
                if obs_path not in grp:
                    raise LoaderInstantiationError(
                        f"obs key '{obs_path}' missing in {files[0]}/{data_key}/{demos[0]}"
                    )
                arr = grp[obs_path]
                schema[f"obs.{key}"] = {
                    "dtype": str(arr.dtype),
                    "shape": [None] + list(arr.shape),
                }
            if action_key not in grp:
                raise LoaderInstantiationError(
                    f"action key '{action_key}' missing in {files[0]}/{data_key}/{demos[0]}"
                )
            actions = grp[action_key]
            schema["actions"] = {
                "dtype": str(actions.dtype),
                "shape": [None] + list(actions.shape),
            }

    return {"batch_schema": schema}


# ---------- container-side lerobot probe (lerobot_hf) ----------

_PYVER_PROBE = r"""
import sys, json
print(json.dumps({"version": list(sys.version_info[:3])}))
"""


def get_container_python_version(container: str, *, timeout_s: int = 30) -> tuple[int, int, int]:
    cmd = ["docker", "exec", "-i", container, "python3", "-c", _PYVER_PROBE]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s)
    if result.returncode != 0:
        raise RuntimeError(
            f"python version probe failed (rc={result.returncode}): "
            f"{(result.stderr or result.stdout).strip()}"
        )
    try:
        v = json.loads(result.stdout.strip().split("\n")[-1])["version"]
    except (json.JSONDecodeError, KeyError) as e:
        raise RuntimeError(f"python version probe output not parseable: {result.stdout!r} ({e})")
    return tuple(v)  # type: ignore[return-value]


def assert_python_compatible_for_lerobot(container: str) -> None:
    actual = get_container_python_version(container)
    if actual < LEROBOT_MIN_PYTHON:
        actual_str = ".".join(str(x) for x in actual)
        min_str = ".".join(str(x) for x in LEROBOT_MIN_PYTHON)
        raise IncompatiblePythonError(
            f"container '{container}' has python {actual_str}; "
            f"lerobot requires python >= {min_str}. "
            f"Either rebuild the policy container on a python>=3.12 base "
            f"(re-run env-generator with a newer base image), or use Mode A "
            f"(benchmark-native dataset) instead."
        )


_INSTALL_PROBE = r"""
import importlib, json, sys
mod_name = sys.argv[1]
try:
    importlib.import_module(mod_name)
    print(json.dumps({"installed": True}))
except ImportError:
    print(json.dumps({"installed": False}))
"""


def is_module_importable(container: str, module_name: str, *, timeout_s: int = 30) -> bool:
    cmd = ["docker", "exec", "-i", container, "python3", "-c", _INSTALL_PROBE, module_name]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s)
    if result.returncode != 0:
        return False
    try:
        return bool(json.loads(result.stdout.strip().split("\n")[-1]).get("installed"))
    except json.JSONDecodeError:
        return False


def ensure_lerobot_installed(container: str, *, timeout_s: int = 600) -> None:
    if is_module_importable(container, "lerobot"):
        return
    for installer in (["uv", "pip", "install", "lerobot"],
                      ["pip", "install", "lerobot"],
                      ["python3", "-m", "pip", "install", "lerobot"]):
        cmd = ["docker", "exec", "-i", container] + installer
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s)
        if result.returncode == 0 and is_module_importable(container, "lerobot"):
            return
    raise LoaderInstantiationError(
        f"failed to install lerobot in container '{container}'. "
        f"Try `docker exec {container} pip install lerobot` manually and retry."
    )


# `lerobot.common.*` was flattened to `lerobot.*` in lerobot 0.5 -- which is the
# very release the LEROBOT_MIN_PYTHON >= 3.12 gate above exists for, so pinning
# the old path meant the probe could only succeed on a version this file already
# refuses to run. Try both, newest first, and report every path tried when none
# imports rather than the last exception alone.
_LEROBOT_PROBE = r"""
import importlib, json, sys
repo_id = sys.argv[1]
CANDIDATES = ("lerobot.datasets.lerobot_dataset", "lerobot.common.datasets.lerobot_dataset")
LRD = None
tried = []
for module_path in CANDIDATES:
    try:
        LRD = getattr(importlib.import_module(module_path), "LeRobotDataset")
        break
    except Exception as e:
        tried.append(f"{module_path}: {type(e).__name__}: {e}")
if LRD is None:
    print(json.dumps({"error": "no LeRobotDataset import path worked -- " + " | ".join(tried)}))
    sys.exit(2)
try:
    ds = LRD(repo_id=repo_id)
    rec = ds[0]
except Exception as e:
    print(json.dumps({"error": f"{type(e).__name__}: {e}"}))
    sys.exit(2)

def _ser(rec):
    out = {}
    if isinstance(rec, dict):
        for k, v in rec.items():
            sub = _ser(v)
            if isinstance(sub, dict):
                for sk, sv in sub.items():
                    out[f"{k}.{sk}"] = sv
            else:
                out[k] = sub
        return out
    dtype = str(getattr(rec, "dtype", type(rec).__name__)).replace("torch.", "")
    shape = list(getattr(rec, "shape", []))
    return {"dtype": dtype, "shape": [None] + shape if shape else []}

leaves = _ser(rec)
schema = {k: v for k, v in leaves.items() if isinstance(v, dict) and "dtype" in v}
print(json.dumps({"batch_schema": schema}))
"""


def instantiate_lerobot_in_container(
    container: str, repo_id: str, *, timeout_s: int = 300,
) -> dict:
    cmd = ["docker", "exec", "-i", container, "python3", "-c", _LEROBOT_PROBE, repo_id]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s)
    if result.returncode != 0:
        last = (result.stdout or "").strip().split("\n")[-1] if result.stdout else ""
        try:
            err = json.loads(last).get("error", "<no error>")
        except Exception:
            err = (result.stderr or "").strip() or last
        raise LoaderInstantiationError(
            f"lerobot probe for repo_id={repo_id!r} failed (rc={result.returncode}): {err}"
        )
    try:
        return json.loads(result.stdout.strip().split("\n")[-1])
    except json.JSONDecodeError as e:
        raise LoaderInstantiationError(
            f"lerobot probe output not JSON: {result.stdout!r} ({e})"
        )


# ---------- top-level capture ----------

def capture(
    *,
    name: str,
    source: str,
    format: str,
    linked_benchmark: str | None,
    url: str,
    download_cmd: str,
    host_root: str,
    mount_point: str,
    loader_options: Mapping[str, Any],
    captured_via: str,
    container: str | None = None,    # required for lerobot_hf
    out_path: Path | None = None,
    force: bool = False,
    timeout_s: int = 600,
) -> Path:
    if source not in {"benchmark-native", "lerobot-hf"}:
        raise ValueError(f"unknown source: {source!r}")
    if format not in {"robomimic_hdf5", "lerobot_hf", "custom_hdf5"}:
        raise ValueError(f"unknown format: {format!r}")

    out_path = out_path or DATASETS_DIR / f"{name}.json"
    if out_path.exists() and not force:
        return out_path

    # Probe for batch_schema
    if format == "lerobot_hf":
        if container is None:
            raise ValueError("lerobot_hf format requires container=<name>")
        assert_python_compatible_for_lerobot(container)
        ensure_lerobot_installed(container)
        repo_id = loader_options.get("repo_id")
        if not repo_id:
            raise ValueError("lerobot_hf requires loader.options.repo_id")
        probe = instantiate_lerobot_in_container(container, repo_id, timeout_s=timeout_s)
    elif format == "robomimic_hdf5":
        probe = probe_hdf5_schema(
            host_root=host_root,
            hdf5_glob=loader_options.get("hdf5_glob", "*.hdf5"),
            data_key=loader_options.get("data_key", "data"),
            obs_keys=list(loader_options.get("obs_keys", [])),
            action_key=loader_options.get("action_key", "actions"),
        )
    else:  # custom_hdf5
        probe = probe_hdf5_schema(
            host_root=host_root,
            hdf5_glob=loader_options.get("file_glob", "*.hdf5"),
            data_key="",
            obs_keys=list(loader_options.get("obs_keys", [])),
            action_key=loader_options.get("action_key", "actions"),
            record_paths=list(loader_options.get("record_paths", [])),
        )

    # Mode A bonus: copy gripper_convention from linked benchmark if available
    gripper = None
    if source == "benchmark-native" and linked_benchmark:
        gripper = lookup_benchmark_gripper_convention(linked_benchmark)

    spec = {
        "name": name,
        "schema_version": SCHEMA_VERSION,
        "source": source,
        "format": format,
        "linked_benchmark": linked_benchmark,
        "url": url,
        "download_cmd": download_cmd,
        "host_root": host_root,
        "mount_point": mount_point,
        "loader": {"options": dict(loader_options)} if loader_options else {},
        "batch_schema": probe["batch_schema"],
        "captured_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00"),
        "captured_via": captured_via,
    }
    if gripper:
        spec["gripper_convention"] = gripper

    write_spec(spec, out_path, force=force)
    return out_path


def main():
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("--name", required=True)
    p.add_argument("--source", required=True, choices=["benchmark-native", "lerobot-hf"])
    p.add_argument("--format", required=True,
                   choices=["robomimic_hdf5", "lerobot_hf", "custom_hdf5"])
    p.add_argument("--linked-benchmark", default=None)
    p.add_argument("--url", required=True)
    p.add_argument("--download-cmd", required=True)
    p.add_argument("--host-root", required=True)
    p.add_argument("--mount-point", required=True)
    p.add_argument("--loader-options", required=True, help="JSON string")
    p.add_argument("--captured-via", required=True)
    p.add_argument("--container", default=None,
                   help="required only for format=lerobot_hf")
    p.add_argument("--out", default=None)
    p.add_argument("--force", action="store_true")
    args = p.parse_args()

    out = capture(
        name=args.name,
        source=args.source,
        format=args.format,
        linked_benchmark=args.linked_benchmark,
        url=args.url,
        download_cmd=args.download_cmd,
        host_root=args.host_root,
        mount_point=args.mount_point,
        loader_options=json.loads(args.loader_options),
        captured_via=args.captured_via,
        container=args.container,
        out_path=Path(args.out) if args.out else None,
        force=args.force,
    )
    print(f"[capture_dataset_spec] wrote {out}")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Capture a benchmark's obs/action spec after the L1 smoke test passes.

This is a sub-skill helper for benchmark-generator. It runs an env
introspection snippet (either in the current interpreter or inside a docker
container via `docker exec`), then writes the result to:

  1. ~/.claude/skills/benchmark-generator/registry/<benchmark>.json
  2. The repo's <repo>/benchmark.md, inside the
     <!-- BEGIN OBS_ACTION_SPEC --> ... <!-- END OBS_ACTION_SPEC --> sentinel
     block (idempotent: the block is replaced on re-run).

The introspection logic itself is small and self-contained — it is emitted
as a Python snippet (see INTROSPECT_SNIPPET below) that prints a single
JSON line to stdout.

Usage:
    # Common case: run inside the already-built image via docker exec.
    python capture_spec.py \\
        --repo-path /home/yjin/repos/LIBERO \\
        --benchmark-name libero \\
        --env-id libero_spatial_no_noops \\
        --make-expr 'OffScreenRenderEnv(...)' \\
        --container LIBERO_container

    # Or, when already inside the container (no --container flag):
    python capture_spec.py \\
        --repo-path /workspace/LIBERO \\
        --benchmark-name libero \\
        --env-id libero_spatial_no_noops \\
        --make-expr 'OffScreenRenderEnv(...)' \\
        --registry-dir /tmp/spec_out  # tell the script where to drop JSON

Output sentinels and side effects are documented in registry/README.md and
SKILL.md (Step 6.5).
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple


# Default whitelist for obs_spec: only the robot interface (cameras + robot
# proprio) is invariant across tasks of a benchmark. Object-pose keys
# (`<object>_pos`, `<object>_to_robot0_eef_pos`, ...) and aggregated
# `object-state` change per task / suite and are NOT part of the policy
# interface — drop them by default.
ROBOT_KEY_RE = re.compile(r"^robot\d*[_-]")
CAMERA_KINDS = {"image_primary", "image_wrist", "image_other",
                "depth", "pointcloud", "segmentation"}

# Per-benchmark-family default proprio regex. When --benchmark-name matches a
# key here and --include-keys-regex is not given, the value is used as the
# additive include regex (on top of the default ^robot\d*[_-] match). Pass
# --include-keys-regex to override / extend; for unregistered names a stderr
# warning is printed but capture still proceeds with the default behavior.
BENCHMARK_PROPRIO_REGEX = {
    "libero":    r"^robot\d*[_-]",
    "robocasa":  r"^robot\d*[_-]",
    # NOTE: `extra.*` keys (extra.is_grasped, extra.tcp_pose, extra.goal_pos, …)
    # are TASK-specific in ManiSkill — they vary across PickCube / PushCube /
    # StackCube etc., so cross-task verify fails if we treat them as proprio.
    # Only `agent.*` (robot proprio) and `sensor_data.*` (cameras / depth /
    # segmentation) are task-invariant. See TS-036.
    "maniskill": r"^(agent|sensor_data)\.",
    "lerobot":   r"^observation\.state",
    "robotwin":  r"^(robot\d*[_-]|proprioception\.)",
}


def _filter_obs_spec(obs_spec: Dict[str, Any], extra_regex: str | None = None
                     ) -> Tuple[Dict[str, Any], List[str]]:
    """Drop keys that are not (camera | robot proprio).

    Returns (filtered_dict, dropped_keys). Override the inclusion rule via
    `extra_regex` — anything matching it is *also* kept on top of the
    defaults (use for benchmarks like LeRobot whose proprio keys live under
    `observation.state` rather than `robot0_*`).
    """
    extra = re.compile(extra_regex) if extra_regex else None
    kept: Dict[str, Any] = {}
    dropped: List[str] = []
    for k, v in obs_spec.items():
        kind = v.get("kind", "<UNKNOWN>")
        if kind in CAMERA_KINDS:
            kept[k] = v
        elif ROBOT_KEY_RE.match(k):
            kept[k] = v
        elif extra and extra.search(k):
            kept[k] = v
        else:
            dropped.append(k)
    return kept, dropped


def _diff_records(main: Dict[str, Any], other: Dict[str, Any]
                  ) -> List[str]:
    """Compare two captured records on the parts that should be invariant
    across tasks of the same benchmark. Returns a list of human-readable
    mismatches; empty list means they agree."""
    diffs: List[str] = []
    a, b = main["action_spec"], other["action_spec"]
    for f in ("shape", "dtype", "low", "high", "controller", "components",
              "gripper_convention"):
        if a.get(f) != b.get(f):
            diffs.append(f"action_spec.{f}: main={a.get(f)!r}  other={b.get(f)!r}")
    keys_a = set(main["obs_spec"].keys())
    keys_b = set(other["obs_spec"].keys())
    only_a = keys_a - keys_b
    only_b = keys_b - keys_a
    if only_a:
        diffs.append(f"obs_spec keys only in main: {sorted(only_a)}")
    if only_b:
        diffs.append(f"obs_spec keys only in verify: {sorted(only_b)}")
    for k in keys_a & keys_b:
        sa = main["obs_spec"][k]
        sb = other["obs_spec"][k]
        if sa.get("shape") != sb.get("shape"):
            diffs.append(f"obs_spec[{k!r}].shape: main={sa.get('shape')!r}  other={sb.get('shape')!r}")
        if sa.get("dtype") != sb.get("dtype"):
            diffs.append(f"obs_spec[{k!r}].dtype: main={sa.get('dtype')!r}  other={sb.get('dtype')!r}")
        if sa.get("kind") != sb.get("kind"):
            diffs.append(f"obs_spec[{k!r}].kind: main={sa.get('kind')!r}  other={sb.get('kind')!r}")
    return diffs


# Snippet executed to introspect the env. Receives ENV_BUILD_EXPR (a Python
# expression that returns a fresh env) and ENV_SETUP_BLOCK (zero or more
# Python statements that run before ENV_BUILD_EXPR — useful for envs whose
# construction needs imports / config init beyond a single expression).
# Prints one JSON line to stdout.
INTROSPECT_SNIPPET = r"""
import json, sys, numpy as np

ENV_SETUP_BLOCK


def _to_numpy(x):
    # Handle torch tensors and jax arrays before falling back to np.asarray.
    if hasattr(x, 'detach'):  # torch.Tensor
        try:
            return x.detach().cpu().numpy()
        except Exception:
            pass
    if type(x).__module__.startswith('jax') or hasattr(x, '__jax_array__'):
        try:
            return np.asarray(x)
        except Exception:
            pass
    return x

def _dtype(x):
    try:
        return str(np.asarray(_to_numpy(x)).dtype)
    except Exception:
        return type(x).__name__

def _shape(x):
    try:
        return list(np.asarray(_to_numpy(x)).shape)
    except Exception:
        return []

def _kind(name, arr):
    n = name.lower()
    shape = _shape(arr)
    if any(k in n for k in ("rgb", "image")) and len(shape) >= 2:
        return "image_wrist" if any(k in n for k in ("wrist", "eye_in_hand", "hand")) else "image_primary"
    if "depth" in n:
        return "depth"
    if "point" in n and "cloud" in n:
        return "pointcloud"
    if "seg" in n:
        return "segmentation"
    if "gripper" in n and ("qpos" in n or "pos" in n or "state" in n):
        return "proprio_gripper"
    if "eef_pos" in n or n.endswith("_pos") and "joint" not in n and "ee_pose" not in n:
        return "proprio_pos"
    if "eef_quat" in n or n.endswith("_quat") or n.endswith("_orn"):
        return "proprio_quat"
    if "axis_angle" in n or "axisangle" in n:
        return "proprio_axisangle"
    if "joint_pos" in n or "qpos" in n:
        return "proprio_joint"
    if "joint_vel" in n or "qvel" in n or n.endswith("_vel"):
        return "proprio_velocity"
    if "proprio" in n or "state" in n or "robot0" in n:
        return "proprio_other"
    if "language" in n or "task" in n or "instruction" in n:
        return "language"
    if len(shape) == 0 or (len(shape) == 1 and shape[0] <= 16):
        return "scalar"
    return "<UNHANDLED>"

env = ENV_BUILD_EXPR
out = {"obs_spec": {}, "action_spec": {}, "step_signature": "<UNKNOWN>"}

# Reset
try:
    res = env.reset()
except Exception as e:
    print(json.dumps({"error": "env.reset() failed: " + repr(e)}))
    sys.exit(1)
obs = res[0] if isinstance(res, tuple) else res

# Action space — try gym-style env.action_space first, then robosuite-style
# env.action_spec which returns (low, high) tuples, then fall through to inner env.
def _resolve_action(env_):
    asp_ = getattr(env_, "action_space", None)
    if asp_ is not None and hasattr(asp_, "shape"):
        try:
            return {
                "shape": list(asp_.shape),
                "dtype": str(np.dtype(getattr(asp_, "dtype", "float64"))),
                "low": np.asarray(asp_.low).tolist(),
                "high": np.asarray(asp_.high).tolist(),
            }
        except Exception:
            pass
    a_pair = getattr(env_, "action_spec", None)
    # dm_env style: action_spec is a method returning a BoundedArray.
    if callable(a_pair):
        try:
            a_pair = a_pair()
        except Exception:
            a_pair = None
    # dm_env BoundedArray (has .shape/.dtype/.minimum/.maximum) — unify to (low, high) tuple.
    if a_pair is not None and not isinstance(a_pair, tuple) \
            and hasattr(a_pair, "minimum") and hasattr(a_pair, "maximum"):
        try:
            lo = np.asarray(a_pair.minimum)
            hi = np.asarray(a_pair.maximum)
            return {"shape": list(getattr(a_pair, "shape", lo.shape)),
                    "dtype": str(getattr(a_pair, "dtype", lo.dtype)),
                    "low": lo.tolist(), "high": hi.tolist()}
        except Exception:
            pass
    if isinstance(a_pair, tuple) and len(a_pair) == 2:
        try:
            lo, hi = np.asarray(a_pair[0]), np.asarray(a_pair[1])
            return {"shape": list(lo.shape), "dtype": str(lo.dtype),
                    "low": lo.tolist(), "high": hi.tolist()}
        except Exception:
            pass
    return None

resolved = _resolve_action(env)
if resolved is None:
    inner = getattr(env, "env", None)
    if inner is not None:
        resolved = _resolve_action(inner)

if resolved is not None:
    out["action_spec"].update(resolved)
else:
    out["action_spec"].update({"shape": ["<UNKNOWN>"], "dtype": "<UNKNOWN>",
                                "low": "<UNKNOWN>", "high": "<UNKNOWN>"})

# Controller introspection — three branches:
#   1. legacy robosuite: env.robots[0].controller.<name|control_type|input_type>
#   2. robosuite >= 1.5: env.robots[0].composite_controller.part_controllers (dict)
#   3. ManiSkill 3.x:    env.agent.controller.controllers (dict of part → controller)
# See TS-037.
controller = "<UNKNOWN>"
components_from_composite = None
# Stable iteration order — known parts first, unknown last. Covers robosuite
# multi-arm naming (right/left/...) AND ManiSkill (arm/gripper/base/torso).
PART_ORDER = ["right", "right_gripper", "left", "left_gripper",
              "arm", "gripper",
              "base", "torso", "head"]
try:
    # Branch 1+2: robosuite-style — env.robots[0]
    bot = getattr(env, "robots", [None])[0]
    if bot is not None:
        ctrl = getattr(bot, "controller", None)
        if ctrl is not None:
            controller = type(ctrl).__name__
            for attr in ("name", "control_type", "input_type"):
                v = getattr(ctrl, attr, None)
                if v:
                    controller = str(v)
                    break
        else:
            # robosuite >= 1.5.x: legacy `.controller` is None; dispatch lives on
            # `.composite_controller.part_controllers` (an OrderedDict-like).
            composite = getattr(bot, "composite_controller", None)
            if composite is not None:
                parts = getattr(composite, "part_controllers", None) or {}
                # Stable order: known parts first, then any unknown ones in dict order.
                ordered_keys = [p for p in PART_ORDER if p in parts]
                ordered_keys += [p for p in parts if p not in PART_ORDER]
                pieces = []
                comps = []
                for pname in ordered_keys:
                    pc = parts[pname]
                    pcname = type(pc).__name__
                    pieces.append("{}={}".format(pname, pcname))
                    cd = int(getattr(pc, "control_dim", 0) or 0)
                    if cd > 0:
                        if cd == 1:
                            comps.append(pname)
                        else:
                            comps.extend(["{}_{}".format(pname, i) for i in range(cd)])
                if pieces:
                    controller = "CompositeController(" + ", ".join(pieces) + ")"
                if comps:
                    components_from_composite = comps
except Exception:
    pass

# Branch 3: ManiSkill — env.agent.controller.controllers (only if branches 1/2
# left controller as <UNKNOWN>). ManiSkill stores parts under
# env.agent.controller.controllers["arm" | "gripper" | ...] where each entry
# is a sub-controller like PDJointPosController / PDJointPosMimicController.
if controller == "<UNKNOWN>":
    try:
        agent = getattr(env, "agent", None)
        ms_ctrl = getattr(agent, "controller", None) if agent is not None else None
        ms_parts = getattr(ms_ctrl, "controllers", None) if ms_ctrl is not None else None
        if ms_parts:
            ordered_keys = [p for p in PART_ORDER if p in ms_parts]
            ordered_keys += [p for p in ms_parts if p not in PART_ORDER]
            pieces = []
            comps = []
            for pname in ordered_keys:
                pc = ms_parts[pname]
                pcname = type(pc).__name__
                pieces.append("{}={}".format(pname, pcname))
                # ManiSkill controllers expose joint count via control_dim or
                # by inspecting their action_space; control_dim is the modern path.
                cd = int(getattr(pc, "control_dim", 0) or 0)
                if cd == 0:
                    aspace = getattr(pc, "action_space", None)
                    cd = int(getattr(aspace, "shape", [0])[0]) if aspace is not None else 0
                if cd > 0:
                    if cd == 1:
                        comps.append(pname)
                    else:
                        comps.extend(["{}_{}".format(pname, i) for i in range(cd)])
            if pieces:
                controller = "CombinedController(" + ", ".join(pieces) + ")"
            if comps:
                components_from_composite = comps
    except Exception:
        pass

out["action_spec"]["controller"] = controller
if components_from_composite is not None:
    out["action_spec"]["components"] = components_from_composite

# Step once with safe action to confirm step signature
try:
    shp = out["action_spec"].get("shape")
    if isinstance(shp, list) and shp and isinstance(shp[0], int):
        a = np.zeros(shp[0], dtype=np.float64)
        # Force gripper dim (last) to a benign open value (-1 in robosuite OSC)
        if shp[0] >= 1:
            a[-1] = -1.0
    else:
        a = None
    step_out = env.step(a) if a is not None else None
    if step_out is not None:
        out["step_signature"] = "{}-tuple".format(len(step_out))
except Exception as e:
    out["step_signature"] = "<UNKNOWN: " + repr(e)[:80] + ">"

# Obs spec walk
def walk(o, prefix=""):
    if isinstance(o, dict):
        for k, v in o.items():
            walk(v, prefix + ("." if prefix else "") + str(k))
        return
    out["obs_spec"][prefix or "<root>"] = {
        "dtype": _dtype(o),
        "shape": _shape(o),
        "kind": _kind(prefix, o),
    }

walk(obs)

# Heuristic: gripper convention
gconv = {"open": "<UNKNOWN>", "close": "<UNKNOWN>", "binary": "<UNKNOWN>"}
ctrl_lower = controller.lower()
# Robosuite family detection: legacy ctrl names + composite controller part names
# (operationalspace = OSC family; simplegrip / gripcontroller = robosuite gripper).
robosuite_family_markers = (
    "osc_pose", "osc_position", "joint_pos", "joint_vel", "joint_torque",
    "operationalspace",
)
is_robosuite_family = any(k in ctrl_lower for k in robosuite_family_markers)
if is_robosuite_family:
    # robosuite family: -1 = open, +1 = close, binary
    gconv = {"open": -1, "close": 1, "binary": True}
    # Index lookup: prefer composite-derived components (gripper part inserted at known position).
    comps = out["action_spec"].get("components")
    if isinstance(comps, list):
        for i, c in enumerate(comps):
            if isinstance(c, str) and "gripper" in c.lower():
                gconv["index"] = i
                break
    if "index" not in gconv:
        shp = out["action_spec"].get("shape")
        if isinstance(shp, list) and shp and isinstance(shp[0], int):
            gconv["index"] = shp[0] - 1
out["action_spec"]["gripper_convention"] = gconv

# Components default — only set if composite_controller block didn't already populate.
if "components" not in out["action_spec"]:
    shape = out["action_spec"].get("shape")
    n_dims = shape[0] if isinstance(shape, list) and shape and isinstance(shape[0], int) else 0
    if n_dims == 7 and "osc_pose" in ctrl_lower:
        out["action_spec"]["components"] = ["dx","dy","dz","drx","dry","drz","gripper"]
    elif n_dims == 7 and "joint_pos" in ctrl_lower:
        out["action_spec"]["components"] = ["q1","q2","q3","q4","q5","q6","gripper"]
    else:
        out["action_spec"]["components"] = ["<UNKNOWN>"] * n_dims

# Notes
if "agentview_image" in out["obs_spec"]:
    out["obs_spec"]["agentview_image"]["notes"] = "robosuite renders upside-down — flipud+fliplr for upright"
for k, v in out["obs_spec"].items():
    if v["kind"] == "proprio_quat":
        v["notes"] = "xyzw layout (robosuite/mujoco convention)"

print(json.dumps(out))
"""


SENTINEL_BEGIN = "<!-- BEGIN OBS_ACTION_SPEC -->"
SENTINEL_END = "<!-- END OBS_ACTION_SPEC -->"


def _run_introspect(make_expr: str, setup_block: str, container: str | None) -> Dict[str, Any]:
    snippet = INTROSPECT_SNIPPET.replace("ENV_BUILD_EXPR", make_expr)
    snippet = snippet.replace("ENV_SETUP_BLOCK", setup_block or "")
    if container:
        # Run via docker exec.
        cmd = ["docker", "exec", container, "python", "-c", snippet]
    else:
        cmd = [sys.executable, "-c", snippet]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(
            f"introspect failed (rc={proc.returncode})\nstdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
        )
    last_line = (proc.stdout or "").strip().splitlines()[-1] if proc.stdout.strip() else ""
    if not last_line:
        raise RuntimeError("introspect produced no output:\n" + proc.stderr)
    try:
        data = json.loads(last_line)
    except json.JSONDecodeError as e:
        raise RuntimeError(f"introspect output not JSON: {e}\nlast line: {last_line!r}\nstderr:\n{proc.stderr}")
    if "error" in data:
        raise RuntimeError("introspect reported error: " + data["error"])
    return data


def _build_record(args, introspect: Dict[str, Any]) -> Dict[str, Any]:
    # Resolve proprio include regex: explicit --include-keys-regex wins; else
    # fall back to the per-benchmark-family default; else default-match alone
    # (with a stderr warning for unregistered family names so the user knows).
    extra_regex = getattr(args, "include_keys_regex", None)
    if not extra_regex:
        extra_regex = BENCHMARK_PROPRIO_REGEX.get(args.benchmark_name)
        if extra_regex is None:
            print(
                "note: no proprio regex registered for benchmark "
                f"{args.benchmark_name!r}; only default ^robot\\d*[_-] applies. "
                "Register in BENCHMARK_PROPRIO_REGEX or pass --include-keys-regex "
                "if proprio keys live elsewhere.",
                file=sys.stderr,
            )
    obs_spec, dropped = _filter_obs_spec(
        introspect.get("obs_spec", {}),
        extra_regex=extra_regex,
    )
    return {
        "benchmark_name": args.benchmark_name,
        "schema_version": 1,
        "captured_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "captured_from": {
            "repo_path": str(Path(args.repo_path).resolve()),
            "env_id": args.env_id,
            "make_expr": args.make_expr,
            "category": args.category,
        },
        "obs_spec": obs_spec,
        "action_spec": introspect.get("action_spec", {}),
        "task_description_source": args.task_description_source or "<UNKNOWN>",
        "step_signature": introspect.get("step_signature", "<UNKNOWN>"),
        "smoke_test_passed": True,
        "dropped_task_specific_keys": dropped,
    }


def _spec_to_md(spec: Dict[str, Any]) -> str:
    obs_rows = []
    for k, v in spec.get("obs_spec", {}).items():
        obs_rows.append(
            f"| `{k}` | `{v.get('dtype','?')}` | `{v.get('shape','?')}` | {v.get('kind','?')} | {v.get('notes','')} |"
        )
    obs_table = "\n".join(obs_rows) if obs_rows else "| — | — | — | — | — |"

    act = spec.get("action_spec", {})
    gconv = act.get("gripper_convention", {})
    cap = spec.get("captured_from", {})
    json_body = json.dumps(spec, indent=2)
    return (
        "## Observation / Action spec (auto-captured)\n\n"
        f"Captured by `benchmark-generator` at `{spec.get('captured_at','?')}` from "
        f"env `{cap.get('env_id','?')}` (build expression `{cap.get('make_expr','?')}`).\n\n"
        "Re-run the skill to refresh; this block is owned by the skill — "
        "manual edits will be overwritten.\n\n"
        "### obs_spec\n\n"
        "| key | dtype | shape | kind | notes |\n"
        "|-----|-------|-------|------|-------|\n"
        f"{obs_table}\n\n"
        "### action_spec\n\n"
        "| field | value |\n"
        "|-------|-------|\n"
        f"| shape | `{act.get('shape','?')}` |\n"
        f"| dtype | `{act.get('dtype','?')}` |\n"
        f"| low | `{act.get('low','?')}` |\n"
        f"| high | `{act.get('high','?')}` |\n"
        f"| controller | `{act.get('controller','?')}` |\n"
        f"| components | `{act.get('components','?')}` |\n"
        f"| gripper_convention | `open={gconv.get('open','?')}, "
        f"close={gconv.get('close','?')}, binary={gconv.get('binary','?')}, "
        f"index={gconv.get('index','?')}` |\n\n"
        f"- `task_description_source`: `{spec.get('task_description_source','?')}`\n"
        f"- `step_signature`: `{spec.get('step_signature','?')}`\n\n"
        f"Authoritative JSON (copy of "
        f"`~/.claude/skills/benchmark-generator/registry/{spec['benchmark_name']}.json`):\n\n"
        "```json\n"
        f"{json_body}\n"
        "```\n"
    )


def _patch_benchmark_md(md_path: Path, body: str) -> None:
    block = f"{SENTINEL_BEGIN}\n{body}\n{SENTINEL_END}"
    if not md_path.is_file():
        md_path.write_text(f"# Benchmark Spec\n\n{block}\n")
        return
    text = md_path.read_text()
    if SENTINEL_BEGIN in text and SENTINEL_END in text:
        before = text.split(SENTINEL_BEGIN)[0].rstrip() + "\n\n"
        after_part = text.split(SENTINEL_END, 1)[1]
        text = before + block + after_part
    else:
        if not text.endswith("\n"):
            text += "\n"
        text += "\n" + block + "\n"
    md_path.write_text(text)


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--repo-path", required=True, type=Path)
    p.add_argument("--benchmark-name", required=True,
                   help="lowercase canonical family name, e.g. libero")
    p.add_argument("--env-id", required=True,
                   help="env identifier used in {{SMOKE_ENV_ID}} (e.g. libero_spatial_no_noops)")
    p.add_argument("--make-expr", required=True,
                   help="one-line Python expression that returns a fresh env "
                        "(mirrors {{SMOKE_ENV_BUILD}})")
    p.add_argument("--setup",
                   default="",
                   help="optional Python statements run before --make-expr "
                        "(use ';' for multi-statement, or pass a file via @path)")
    p.add_argument("--verify-make-expr",
                   default=None,
                   help="optional second env-build expression for cross-task "
                        "consistency check; the captured spec from this task "
                        "is diffed against the main one and any disagreement "
                        "(action_spec, filtered obs_spec) aborts with exit 3. "
                        "Use to confirm the canonical interface is task-invariant.")
    p.add_argument("--verify-setup",
                   default=None,
                   help="optional setup block for --verify-make-expr; "
                        "defaults to --setup (use this when verifying across "
                        "different suites).")
    p.add_argument("--include-keys-regex",
                   default=None,
                   help="extra regex; obs keys matching it are kept in "
                        "addition to the default whitelist (cameras + "
                        "robot\\d*_ prefix). Use for benchmarks whose "
                        "proprio keys don't follow the robosuite convention.")
    p.add_argument("--container", default=None,
                   help="docker container name to run introspection in (omit if "
                        "calling from inside the container)")
    p.add_argument("--registry-dir", type=Path, default=None,
                   help="override registry dir; defaults to "
                        "~/.claude/skills/benchmark-generator/registry/")
    p.add_argument("--benchmark-md", type=Path, default=None,
                   help="path to benchmark.md to patch; defaults to "
                        "<repo-path>/benchmark.md")
    p.add_argument("--category", default="<UNKNOWN>", choices=["IL", "RL", "<UNKNOWN>"])
    p.add_argument("--task-description-source", default=None)
    p.add_argument("--dry-run", action="store_true",
                   help="print the record to stdout, do not write files")
    args = p.parse_args()

    # Registry is IL-only. Only IL benchmarks ship the policy_websocket eval
    # client (scripts/run_eval.py) and need a downstream policy_server.py to
    # be generated by policy-generator. RL benchmarks train and eval
    # in-process; they never talk to an external policy server, so capturing
    # an obs/action spec for them produces a JSON nothing reads. Skip early
    # before the (expensive) docker-exec introspection.
    if args.category != "IL":
        print(
            f"⏭  skipping registry capture: category={args.category!r} "
            f"(only IL benchmarks need a registry entry — they are the only "
            f"ones whose run_eval.py talks to an external policy_server over "
            f"WebSocket; RL benchmarks self-contain training and eval)."
        )
        return 0

    setup_block = args.setup
    if setup_block.startswith("@"):
        setup_block = Path(setup_block[1:]).read_text()
    introspect = _run_introspect(args.make_expr, setup_block, args.container)
    record = _build_record(args, introspect)

    # Cross-task consistency check (recommended): re-introspect a second
    # task with the same setup (or --verify-setup) and diff the filtered
    # spec. The robot/camera interface MUST be invariant; any disagreement
    # indicates a misclassification or a benchmark whose interface really
    # does change per task (rare).
    if args.verify_make_expr:
        verify_setup = args.verify_setup if args.verify_setup is not None else setup_block
        if verify_setup.startswith("@"):
            verify_setup = Path(verify_setup[1:]).read_text()
        verify_intro = _run_introspect(args.verify_make_expr, verify_setup, args.container)
        verify_args = argparse.Namespace(**{**vars(args), "make_expr": args.verify_make_expr})
        verify_record = _build_record(verify_args, verify_intro)
        diffs = _diff_records(record, verify_record)
        if diffs:
            print("✗ cross-task consistency check FAILED:", file=sys.stderr)
            for d in diffs:
                print(f"   - {d}", file=sys.stderr)
            print("\n  main make-expr:    " + args.make_expr, file=sys.stderr)
            print("  verify make-expr:  " + args.verify_make_expr, file=sys.stderr)
            print("\nThe canonical robot/camera interface should be invariant "
                  "across tasks of one benchmark. Either (a) the "
                  "--include-keys-regex needs widening for this benchmark, "
                  "(b) the two tasks belong to different benchmarks, or "
                  "(c) the benchmark really has per-task obs/action shape — "
                  "in which case capture them as separate registry entries.",
                  file=sys.stderr)
            return 3
        print(f"✓ cross-task verify passed: {args.env_id} ↔ second task "
              f"have identical action_spec + filtered obs_spec")

    if args.dry_run:
        print(json.dumps(record, indent=2))
        return 0

    registry_dir = args.registry_dir or (
        Path(os.path.expanduser("~/.claude/skills/benchmark-generator/registry"))
    )
    registry_dir.mkdir(parents=True, exist_ok=True)
    out_json = registry_dir / f"{args.benchmark_name}.json"
    out_json.write_text(json.dumps(record, indent=2) + "\n")
    print(f"✓ wrote {out_json}")

    md_path = args.benchmark_md or (Path(args.repo_path) / "benchmark.md")
    _patch_benchmark_md(md_path, _spec_to_md(record))
    print(f"✓ patched {md_path}")

    # Surface unknowns
    unknowns = []
    for key, val in record["action_spec"].items():
        if val == "<UNKNOWN>" or (isinstance(val, dict) and "<UNKNOWN>" in val.values()):
            unknowns.append(f"action_spec.{key}")
    for key, val in record["obs_spec"].items():
        if val.get("kind") in ("<UNKNOWN>", "<UNHANDLED>"):
            unknowns.append(f"obs_spec[{key!r}].kind")
    if unknowns:
        print("⚠ <UNKNOWN>/<UNHANDLED> fields — please fill before claiming done:")
        for u in unknowns:
            print(f"   - {u}")
        return 2

    return 0


if __name__ == "__main__":
    sys.exit(main())

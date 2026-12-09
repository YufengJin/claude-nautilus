"""package-benchmark: the rendered IL eval script, the stub policy server and the spec validator."""
from __future__ import annotations

import json
import os
import runpy
import subprocess
import sys
import types
from pathlib import Path

import pytest

from cli_helpers import PLUGIN_ROOT, run_cli
from test_registry_cli import GATE, registry  # noqa: F401  -- a fixture

ASSETS = PLUGIN_ROOT / "skills" / "package-benchmark" / "assets"
VALIDATOR = "skills/package-benchmark/scripts/validate_spec.py"

# The client side of policy-websocket, as far as run_eval.py uses it. ChunkQueue merges as
# the library does. The policy is a function of how many chunks it has served since its
# last reset (LEAK: since it started); row k of its q-th chunk is (q, k).
WIRE_STUB = """
import os
from types import SimpleNamespace as NS
import numpy as np
class PolicyWebsocketError(Exception): pass
def CameraDecl(**kw): return NS(**kw)
StateDecl = CameraDecl
MERGE = os.environ.get("MERGE", "latest_only")
CHUNKS = [int(n) for n in os.environ.get("CHUNKS", "8").split(",")]
class ChunkQueue:
    def __init__(self, merge): self.merge, self.rows, self.ens = merge, None, None
    def push(self, chunk):
        rows = np.asarray(chunk.rows, dtype=np.float32)
        if self.merge == "temporal_ensemble":
            width = max(len(rows), 0 if self.rows is None else len(self.rows))
            num, den = np.zeros((width, rows.shape[1]), np.float32), np.zeros((width, 1), np.float32)
            if self.ens is not None:
                aged = float(np.exp(-0.01))
                num[:len(self.ens[0])], den[:len(self.ens[1])] = self.ens[0] * aged, self.ens[1] * aged
            num[:len(rows)] += rows
            den[:len(rows)] += 1.0
            self.ens = (num, den)
            self.rows = np.divide(num, den, out=np.zeros_like(num), where=den != 0.0)
        elif self.merge != "latest_only" and self.rows is not None and len(self.rows):
            w = np.float32({"average": 0.5, "weighted_average": 0.7, "conservative": 0.3}[self.merge])
            n = min(len(self.rows), len(rows))
            merged = rows.copy()
            merged[:n] = (1 - w) * self.rows[:n] + w * rows[:n]
            self.rows = merged
        else:
            self.rows = rows.copy()
    def pop(self):
        row, self.rows = self.rows[0].copy(), self.rows[1:]
        if self.ens is not None: self.ens = (self.ens[0][1:], self.ens[1][1:])
        return row
    def must_go(self): return self.rows is None or not len(self.rows)
    def clear(self): self.rows = self.ens = None
# WINDOW="<camera T>,<state T>" negotiates those windows; every request prints what it sent.
T_IMG, T_STATE = (int(n) for n in os.environ.get("WINDOW", "1,1").split(","))
class PolicyClient:
    def __init__(self, addr, **kw):
        camera = NS(source="pixels.top", T=T_IMG, codec="raw", tag=NS(describe=lambda: "stub"))
        self.contract = NS(
            policy=NS(id="stub", checkpoint=None),
            obs_spec=NS(cameras={"image": camera}, state={"state": NS(source="qpos", T=T_STATE)}),
            action_spec=NS(dim=2, horizon=8, dt=0.05, space="x", merge=MERGE,
                           recommended_execute_horizon=3))
        self.queries = self.served = 0
        self.session_id = "s1"
    def __enter__(self): return self
    def __exit__(self, *exc): return False
    def reset(self, **kw):
        if not os.environ.get("LEAK"): self.served = 0
    def get_action(self, values, t=None):
        if self.queries == int(os.environ.get("FAIL_AT", -1)):
            raise PolicyWebsocketError("INFER_FAILED: boom")
        n = CHUNKS[min(self.queries, len(CHUNKS) - 1)]
        image, state = np.asarray(values["images"]["pixels.top"]), np.asarray(values["state"]["qpos"])
        print("AT", t)
        print("SENT", image.shape, image[..., 0, 0, 0].tolist(),
              state.shape, state[..., 0].astype(int).tolist())
        self.queries += 1
        self.served += 1
        print("QUERY", n)
        rows = np.array([[self.served, k] for k in range(n)], dtype=np.float32)
        return NS(horizon=n, rows=rows, actions=rows[None])
"""

# Ends an episode by itself only with ENDS set; its success predicate, true from step 5 on,
# is a method. Frames are nested, so the spec names them by their dotted path.
ENV = '''
import os
class Env:
    def __init__(self): self.t = 0
    def _obs(self):
        frame = np.zeros((3, 4, 6), np.uint8)
        frame[0, 0] = 10 + self.t
        frame[2, 3] = 100
        return {"pixels": {"top": frame}, "qpos": np.full(2, self.t, np.float32)}
    def reset(self, seed=None): return self._obs(), {}
    def step(self, action):
        self.t += 1
        print("STEP")
        return self._obs(), 0.0, bool(os.environ.get("ENDS")) and self.is_success(), False, {}
    def is_success(self): return self.t >= 5
'''
SLOTS = {
    "MAKE_ENV": 'return Env(), ""',
    "EXTRACT_OBS": 'return {"pixels.top": raw_obs["pixels"]["top"]}, {"qpos": raw_obs["qpos"]}',
    "IS_SUCCESS": "return env.is_success()",
}


@pytest.fixture
def spec() -> dict:
    return json.loads((PLUGIN_ROOT / "mcp/nautilus/specs/benchmarks/libero.json").read_text())


@pytest.fixture
def run_eval(tmp_path):
    """Render run_eval.py, run one episode, and return (process, results or None)."""
    def _run(*flags, unfilled: str | None = None, tasks=("a",), edit=("", ""), **env):
        for name in ("scripts", ".nautilus", "stubs/imageio"):
            (tmp_path / name).mkdir(parents=True, exist_ok=True)
        (tmp_path / "stubs" / "policy_websocket.py").write_text(WIRE_STUB)
        (tmp_path / "stubs" / "imageio" / "__init__.py").write_text("")
        (tmp_path / "stubs" / "imageio" / "v2.py").write_text(
            "import os\n"
            "def mimwrite(path, frames, fps):\n"
            "    if os.environ.get('NO_FFMPEG'): raise ValueError('Could not find a backend')\n"
            "    print('VIDEO', len(frames), frames[0].shape, frames[0][3, 0].tolist(),"
            " frames[0][0, 5].tolist(), frames[0][0, 0].tolist())\n")
        (tmp_path / ".nautilus" / "benchmark-spec.json").write_text(json.dumps({
            "benchmark_name": "demo", "control_hz": 20, "tasks": list(tasks),
            "images": {"pixels.top": {"shape": [3, 4, 6], "layout": "CHW", "dtype": "uint8",
                                      "range": "uint8", "color": "bgr", "origin": "lower",
                                      "role": "primary"}},
            "state": {"qpos": {"dim": 2, "dtype": "float32", "layout": ["joint_pos:2"]}},
            "action": {"dim": 2, "space": "x"},
            "language": {"required": False, "source": "<NONE>"},
        }))
        src = (ASSETS / "run_eval.py.template").read_text().replace("# {{BENCHMARK_IMPORTS}}", ENV)
        lines = src.splitlines()
        for slot, body in SLOTS.items():
            if slot != unfilled:
                [at] = [i for i, line in enumerate(lines) if "{{" + slot + "}}" in line]
                lines[at] = "    " + body
        script = tmp_path / "scripts" / "run_eval.py"
        rendered = "\n".join(lines) + "\n"
        assert edit[0] in rendered
        script.write_text(rendered.replace(*edit))
        proc = subprocess.run(
            [sys.executable, str(script), "--policy-addr", "x:1", "--episodes", "1",
             "--log-dir", str(tmp_path / "logs"), *flags],
            capture_output=True, text=True, timeout=60,
            env={**os.environ, "PYTHONPATH": str(tmp_path / "stubs"), **env})
        results = list((tmp_path / "logs").rglob("results.json"))
        return proc, json.loads(results[0].read_text()) if results else None
    return _run


# ------------------------------------------------------------- run_eval.py

@pytest.mark.parametrize("cap, success", [("4", False), ("5", True)])
def test_an_episode_the_step_cap_ends_gets_the_benchmarks_own_verdict(run_eval, cap, success):
    proc, results = run_eval("--max-steps", cap)
    assert proc.returncode == 0, proc.stderr
    [episode] = results["per_episode"]
    assert (episode["steps"], episode["success"], episode.get("error")) == (int(cap), success, None)


def test_is_success_can_ask_the_environment(run_eval):
    proc, results = run_eval("--max-steps", "9", ENDS="1")
    assert proc.returncode == 0, proc.stderr
    [episode] = results["per_episode"]
    assert (episode["steps"], episode["success"], episode.get("error")) == (5, True, None)


@pytest.mark.parametrize("slot", SLOTS)
def test_an_unfilled_slot_is_a_failed_run_not_a_failed_episode(run_eval, slot):
    proc, results = run_eval("--max-steps", "5", unfilled=slot)
    assert proc.returncode != 0
    assert "{{" + slot + "}}" in proc.stderr
    assert results is None
    assert "success rate" not in proc.stdout


@pytest.mark.parametrize("merge", ["latest_only", "temporal_ensemble"])
def test_each_request_is_followed_by_its_own_rows_only(run_eval, merge):
    proc, _ = run_eval("--max-steps", "10", MERGE=merge, CHUNKS="8,2,8,1,1")
    assert proc.returncode == 0, proc.stderr
    log = [line.split()[0] for line in proc.stdout.splitlines() if line.startswith(("QUERY", "STEP"))]
    executed = [len(run.split()) for run in " ".join(log).split("QUERY")[1:]]
    assert executed == [3, 2, 3, 1, 1]


def test_each_request_carries_the_environment_step_of_its_observation(run_eval):
    proc, _ = run_eval("--max-steps", "7")  # three rows per chunk
    assert proc.returncode == 0, proc.stderr
    assert [line for line in proc.stdout.splitlines() if line.startswith("AT")] == [
        "AT 0", "AT 3", "AT 6"]


@pytest.mark.parametrize("window, sent", [
    ("1,1", ["(3, 4, 6) 10 (2,) 0", "(3, 4, 6) 13 (2,) 3"]),
    ("3,1", ["(3, 3, 4, 6) [10, 10, 10] (2,) 0", "(3, 3, 4, 6) [11, 12, 13] (2,) 3"]),
    ("2,3", ["(2, 3, 4, 6) [10, 10] (3, 2) [0, 0, 0]", "(2, 3, 4, 6) [12, 13] (3, 2) [1, 2, 3]"]),
])
def test_each_input_gets_the_window_it_negotiated_from_its_own_episode(run_eval, tmp_path,
                                                                       window, sent):
    # After step t of an episode the frame carries 10 + t and the state t. Three rows run
    # per chunk, so each episode asks at steps 0 and 3, and starts again from step 0.
    proc, _ = run_eval("--max-steps", "4", "--episodes", "2", WINDOW=window)
    assert proc.returncode == 0, proc.stderr
    assert [line for line in proc.stdout.splitlines() if line.startswith("SENT")] == [
        f"SENT {line}" for line in sent * 2]
    code, report = check(traces(tmp_path / "logs")[0])
    assert (report["timing"], report["session"], code) == ({"verdict": "met"}, {"verdict": "met"}, 0)


def test_save_video_writes_a_nested_camera_as_top_down_rgb(run_eval):
    proc, _ = run_eval("--max-steps", "5", "--save-video")
    assert proc.returncode == 0, proc.stderr
    # Row 0 of the raw blue plane becomes the bottom row's third channel, and the last
    # row of the raw red plane becomes the top row's first.
    assert "VIDEO 5 (4, 6, 3) [0, 0, 11] [100, 0, 0] [100, 0, 0]" in proc.stdout


def test_a_missing_video_encoder_does_not_fail_the_run(run_eval):
    proc, results = run_eval("--max-steps", "5", "--save-video", NO_FFMPEG="1")
    assert proc.returncode == 0, proc.stderr
    assert "WARN" in proc.stdout and "imageio[ffmpeg]" in proc.stdout
    assert results["episodes"] == 1


CHECK = "skills/cross-eval/scripts/check_trace.py"
MERGES = ["latest_only", "average", "weighted_average", "conservative", "temporal_ensemble"]
# Executes row k+1 of each chunk at step t+k: the client drops the row for the step it asked at.
SHIFTED = ("queue.push(chunk)\n", "queue.push(chunk)\n                            queue.pop()\n")


def traces(root) -> list:
    return sorted(root.rglob("trace.jsonl"))


def check(trace, *flags) -> tuple[int, dict]:
    proc = run_cli(CHECK, str(trace), *flags)
    assert proc.returncode in (0, 1), proc.stderr  # a verdict, never a crash
    return proc.returncode, json.loads(proc.stdout)


@pytest.mark.parametrize("merge", MERGES)
def test_a_correctly_wired_run_meets_timing_episodes_and_session(run_eval, tmp_path, merge):
    proc, results = run_eval("--max-steps", "9", "--episodes", "2", tasks=("a", "b"),
                             MERGE=merge, CHUNKS="8,2,8")
    assert proc.returncode == 0, proc.stderr
    [trace] = traces(tmp_path / "logs")
    code, report = check(trace)
    assert (report["timing"], report["session"]) == ({"verdict": "met"}, {"verdict": "met"})
    assert report["episodes"] == {"verdict": "unverified"}  # no fresh session yet
    assert (report["episodes_traced"], code) == (4, 0)  # every episode, the task change included

    fresh = tmp_path / "fresh"
    proc, _ = run_eval("--max-steps", "9", "--task", report["fresh"]["task"],
                       "--seed", str(report["fresh"]["seed"]), "--log-dir", str(fresh),
                       tasks=("a", "b"), MERGE=merge, CHUNKS="8,2,8")
    assert proc.returncode == 0, proc.stderr
    code, report = check(trace, "--fresh", str(traces(fresh)[0]))
    assert (report["episodes"], code) == ({"verdict": "met"}, 0)


@pytest.mark.parametrize("merge", MERGES)
def test_rows_shifted_by_one_fail_timing(run_eval, tmp_path, merge):
    proc, _ = run_eval("--max-steps", "9", MERGE=merge, CHUNKS="8,2,8", edit=SHIFTED)
    assert proc.returncode == 0, proc.stderr
    code, report = check(traces(tmp_path / "logs")[0])
    assert (report["timing"]["verdict"], code) == ("failed", 1)
    assert report["timing"]["evidence"]["event"] == "step"


def test_a_queue_not_cleared_at_an_episode_boundary_fails_episodes(run_eval, tmp_path):
    proc, _ = run_eval("--max-steps", "4", "--episodes", "2", MERGE="weighted_average",
                       edit=("queue.clear()\n", "\n"))
    assert proc.returncode == 0, proc.stderr
    code, report = check(traces(tmp_path / "logs")[0])
    assert (report["episodes"]["verdict"], code) == ("failed", 1)


def test_a_policy_that_keeps_state_across_episodes_fails_the_fresh_session(run_eval, tmp_path):
    proc, _ = run_eval("--max-steps", "4", "--episodes", "2", LEAK="1")
    assert proc.returncode == 0, proc.stderr
    [trace] = traces(tmp_path / "logs")
    _, report = check(trace)
    run_eval("--max-steps", "4", "--seed", str(report["fresh"]["seed"]),
             "--log-dir", str(tmp_path / "fresh"), LEAK="1")
    code, report = check(trace, "--fresh", str(traces(tmp_path / "fresh")[0]))
    assert (report["episodes"]["verdict"], code) == ("failed", 1)


def test_an_episode_whose_environment_failed_before_its_reset_is_no_boundary_fault(
        run_eval, tmp_path):
    no_env = ('    return Env(), ""', '    if seed == 0: raise RuntimeError("no display")\n'
              '    return Env(), ""')
    proc, results = run_eval("--max-steps", "4", "--episodes", "2", edit=no_env)
    assert proc.returncode == 0 and "no display" in results["per_episode"][0]["error"]
    code, report = check(traces(tmp_path / "logs")[0])
    assert (report["episodes"]["verdict"], code) == ("unverified", 0)


def test_the_fresh_session_is_taken_from_an_episode_that_reached_the_policy(run_eval, tmp_path):
    """When the last episode failed before its first request, an earlier one is compared."""
    last_fails = ('    return Env(), ""', '    if seed == 1: raise RuntimeError("no display")\n'
                  '    return Env(), ""')
    proc, _ = run_eval("--max-steps", "4", "--episodes", "2", edit=last_fails)
    assert proc.returncode == 0, proc.stderr
    [trace] = traces(tmp_path / "logs")
    _, report = check(trace)
    assert report["fresh"] == {"task": "a", "seed": 0}
    run_eval("--max-steps", "4", "--seed", "0", "--log-dir", str(tmp_path / "fresh"))
    code, report = check(trace, "--fresh", str(traces(tmp_path / "fresh")[0]))
    assert (report["episodes"]["verdict"], code) == ("met", 0)


@pytest.mark.parametrize("shift, verdict", [(0, "met"), (1, "failed")])
def test_a_large_constant_dimension_does_not_hide_a_shift_in_a_small_one(tmp_path, shift, verdict):
    """A gripper held at 255 beside joints moving 1e-3 per step."""
    rows = [[k * 1e-3, 255.0] for k in range(8)]
    events = [{"event": "contract", "merge": "latest_only", "env_dim": 2},
              {"event": "env_reset", "episode": 1, "task": "a", "seed": 0},
              {"event": "reset", "episode": 1, "session": "s"},
              {"event": "request", "episode": 1, "step": 0, "session": "s", "horizon": 8,
               "actions": rows}]
    events += [{"event": "step", "episode": 1, "step": t, "action": rows[t + shift]} for t in range(3)]
    trace = tmp_path / "trace.jsonl"
    trace.write_text("".join(json.dumps(e) + "\n" for e in events))
    assert check(trace)[1]["timing"]["verdict"] == verdict


def test_a_trace_without_episodes_meets_nothing(tmp_path):
    trace = tmp_path / "trace.jsonl"
    trace.write_text(json.dumps({"event": "contract", "merge": "latest_only", "env_dim": 2}) + "\n")
    code, report = check(trace)
    assert {k: report[k]["verdict"] for k in ("timing", "episodes", "session")} == dict.fromkeys(
        ("timing", "episodes", "session"), "unverified")


def test_a_reconnect_within_an_episode_fails_session(run_eval, tmp_path):
    reconnect = ("requests += 1\n",
                 "requests += 1\n                            client.session_id += 'x'\n")
    proc, _ = run_eval("--max-steps", "9", edit=reconnect)
    assert proc.returncode == 0, proc.stderr
    code, report = check(traces(tmp_path / "logs")[0])
    assert (report["session"]["verdict"], code) == ("failed", 1)


def test_a_client_that_carries_on_after_an_error_fails_session(run_eval, tmp_path):
    swallow = ("raise  # the wire is broken", "pass  # the wire is broken")
    run_eval("--max-steps", "9", "--episodes", "2", FAIL_AT="1", edit=swallow)
    code, report = check(traces(tmp_path / "logs")[0])
    assert (report["session"]["verdict"], code) == ("failed", 1)


def test_a_wire_error_is_the_traces_last_event(run_eval, tmp_path):
    proc, results = run_eval("--max-steps", "7", FAIL_AT="1")
    assert proc.returncode != 0 and results is None
    [trace] = traces(tmp_path / "logs")
    last = json.loads(trace.read_text().splitlines()[-1])
    assert (last["event"], last["step"]) == ("error", 3)
    assert "INFER_FAILED: boom" in last["error"]
    code, report = check(trace)
    assert (report["session"], code) == ({"verdict": "met"}, 0)


def test_the_trace_keeps_only_the_first_requests_of_each_episode(run_eval, tmp_path):
    proc, _ = run_eval("--max-steps", "20", "--episodes", "3")
    assert proc.returncode == 0, proc.stderr
    events = [json.loads(line) for line in traces(tmp_path / "logs")[0].read_text().splitlines()]
    for episode in (1, 2, 3):
        mine = [e for e in events if e.get("episode") == episode]
        assert sum(e["event"] == "request" for e in mine) == 2  # TRACED_REQUESTS
        assert [e["step"] for e in mine if e["event"] == "step"] == list(range(6))
        assert mine[-1] == {"event": "episode_end", "episode": episode, "steps": 20,
                            "sessions": ["s1"]}


# ---------------------------------------------------- stub_policy_server.py

@pytest.mark.parametrize("color, channels", [("rgb", 3), ("bgr", 3), ("gray", 1)])
def test_the_stub_demands_a_colour_every_declared_camera_converts_to(
        spec, monkeypatch, color, channels):
    """The library converts rgb <-> bgr, and never gray to a colour."""
    def record(**kw):
        return types.SimpleNamespace(**kw)
    names = ("ActionSpec CameraSpec Capabilities ClientHello LanguageSpec Observation "
             "ObsSpec PolicyInfo PolicyServer StateSpec").split()
    wire = types.SimpleNamespace(BasePolicy=object, **dict.fromkeys(names, record))
    monkeypatch.setitem(sys.modules, "policy_websocket", wire)
    stub = runpy.run_path(str(ASSETS / "stub_policy_server.py"))

    spec["images"]["agentview_image"].update(color=color, shape=[128, 128, channels])
    policy = stub["SpecStubPolicy"](spec, resize=224, horizon=8, seed=0)
    obs_spec, _ = policy.spec(record(cameras=spec["images"], state=spec["state"], language=True))
    image = obs_spec.cameras["image"]
    assert (image.source, image.shape, image.color) == (
        "agentview_image", (224, 224, channels), "gray" if color == "gray" else "rgb")


# -------------------------------------------------------- validate_spec.py

@pytest.fixture
def validate(tmp_path):
    def _validate(spec: dict, *flags):
        path = tmp_path / "spec.json"
        path.write_text(json.dumps(spec))
        return run_cli(VALIDATOR, path, *flags)
    return _validate


def test_a_registered_spec_validates(spec, validate):
    assert validate(spec).returncode == 0


@pytest.mark.parametrize("key", ["open", "close"])
@pytest.mark.parametrize("side", ["low", "high"])
def test_a_gripper_value_beyond_the_one_declared_bound_is_rejected(spec, validate, key, side):
    """With the other side "unbounded", the declared side still holds."""
    action = spec["action"]
    index = action["gripper"]["index"]
    other = "high" if side == "low" else "low"
    action[other] = "unbounded"
    action["gripper"][key] = action[side][index] + (-0.5 if side == "low" else 0.5)
    proc = validate(spec)
    assert proc.returncode == 1
    assert f"action.gripper.{key}" in proc.stderr


@pytest.mark.parametrize("key", ["open", "close"])
def test_a_gripper_value_outside_its_bounds_is_rejected(spec, validate, key):
    action = spec["action"]
    index = action["gripper"]["index"]
    action["gripper"][key] = action["high"][index] + 0.5
    proc = validate(spec)
    assert proc.returncode == 1
    assert f"action.gripper.{key}" in proc.stderr


@pytest.mark.parametrize("value", [float("inf"), float("nan")])
def test_a_number_json_cannot_hold_is_rejected(spec, validate, value):
    """JSON has no infinity: an absent bound is the literal "unbounded"."""
    spec["action"]["high"][2] = value
    proc = validate(spec)
    assert proc.returncode == 1
    assert "action.high[2]" in proc.stderr


def test_a_placeholder_left_as_a_key_is_rejected(spec, validate):
    spec["state"]["<UNKNOWN>"] = spec["state"].pop("robot0_joint_pos")
    proc = validate(spec)
    assert proc.returncode == 1
    assert "<UNKNOWN>" in proc.stderr


@pytest.mark.parametrize("path, value, named", [
    (("action", "low", 0), None, "action.low"),
    (("captured_from",), 5, "captured_from"),
    (("images", "agentview_image", "color"), [], "images.agentview_image.color"),
    (("images", "agentview_image", "dtype"), {}, "images.agentview_image.dtype"),
    (("state", "robot0_joint_pos", "layout"), 5, "state.robot0_joint_pos.layout"),
], ids=lambda v: ".".join(map(str, v)) if isinstance(v, tuple) else None)
def test_a_value_of_the_wrong_type_is_an_error_that_names_the_key(spec, validate, path, value, named):
    *parents, last = path
    node = spec
    for key in parents:
        node = node[key]
    node[last] = value
    proc = validate(spec)
    assert proc.returncode == 1
    assert f"FAIL spec.{named}: " in proc.stderr
    assert "Traceback" not in proc.stderr


# The cross-task check: `null` is the one way to say there is no second task, and only a
# one-task benchmark may say it.

def one_task(spec: dict) -> dict:
    spec["tasks"] = [spec["captured_from"]["env_id"]]
    spec["captured_from"].update(verify_env_id=None, verify_make_expr=None)
    spec["provenance"]["cross_task_verified"] = False
    spec.pop("max_steps", None)  # its prefixes name the tasks just removed
    return spec


def test_a_one_task_spec_validates_without_claiming_a_cross_task_check(spec, validate):
    proc = validate(one_task(spec), "--strict")
    assert proc.returncode == 0, proc.stderr
    assert "cross-task check: not applicable" in proc.stdout


def test_a_one_task_benchmark_can_be_registered(spec, registry):  # noqa: F811
    one_task(spec)["benchmark_name"] = "demo"
    (registry.root / "mcp/nautilus/specs/benchmarks/demo.json").write_text(json.dumps(spec))
    proc = registry.submit(spec="demo", spec_absent_reason=None)
    assert proc.returncode == 0, proc.stderr
    gate = registry.run(GATE, "--plugin-root", registry.root)
    assert gate.returncode == 0, gate.stderr
    [row] = [ln for ln in gate.stdout.splitlines() if ln.startswith("demo ")]
    assert "cross-task check not applicable" in row
    assert not [ln for ln in gate.stdout.splitlines()
                if ln.startswith("warn specs/benchmarks/demo.json") and "verify task" in ln]


def test_the_gate_reports_a_cross_task_check_as_the_validator_does(registry):  # noqa: F811
    """Once as a warning, and not as done in the table."""
    gate = registry.run(GATE, "--plugin-root", registry.root)
    [row] = [ln for ln in gate.stdout.splitlines() if ln.startswith("act ")]
    assert "cross-task check NOT DONE" in row
    assert len([ln for ln in gate.stdout.splitlines()
                if ln.startswith("warn specs/benchmarks/act.json") and "derived:" not in ln
                and ("verify task" in ln or "cross-task" in ln)]) == 1


def test_a_benchmark_with_more_tasks_cannot_skip_the_second_one(spec, validate):
    tasks = spec["tasks"]
    one_task(spec)["tasks"] = tasks
    proc = validate(spec)
    assert proc.returncode == 1
    assert "captured_from.verify_env_id" in proc.stderr


def test_a_spec_without_an_inventory_cannot_skip_the_second_task(spec, validate):
    del one_task(spec)["tasks"]
    proc = validate(spec)
    assert proc.returncode == 1
    assert "captured_from.verify_env_id" in proc.stderr


@pytest.mark.parametrize("key", ["verify_env_id", "verify_make_expr"])
def test_the_two_verify_fields_are_null_together(spec, validate, key):
    one_task(spec)["captured_from"][key] = "something"
    proc = validate(spec)
    assert proc.returncode == 1
    assert "null together" in proc.stderr


def test_a_one_task_spec_cannot_record_a_cross_task_check(spec, validate):
    one_task(spec)["provenance"]["cross_task_verified"] = True
    proc = validate(spec)
    assert proc.returncode == 1
    assert "provenance.cross_task_verified" in proc.stderr


@pytest.mark.parametrize("single", [True, False])
def test_a_second_task_outside_the_inventory_is_rejected(spec, validate, single):
    """A stand-in string is neither a second task nor the statement that there is none."""
    if single:
        one_task(spec)
    spec["captured_from"].update(verify_env_id="<NONE>", verify_make_expr="<NONE>")
    proc = validate(spec)
    assert proc.returncode == 1
    assert "captured_from.verify_env_id" in proc.stderr


@pytest.mark.parametrize("expression", ["", " ", "the first task's"])
def test_the_second_task_needs_an_expression_of_its_own(spec, validate, expression):
    captured = spec["captured_from"]
    captured["verify_make_expr"] = captured["make_expr"] if expression.strip() else expression
    proc = validate(spec)
    assert proc.returncode == 1
    assert "captured_from.verify_make_expr" in proc.stderr


def test_a_recorded_cross_task_check_is_reported_with_its_tasks(spec, validate):
    proc = validate(spec)
    assert proc.returncode == 0, proc.stderr
    [line] = [ln for ln in proc.stdout.splitlines() if ln.startswith("cross-task check:")]
    captured = spec["captured_from"]
    assert line.startswith("cross-task check: recorded as done")
    assert captured["env_id"] in line and captured["verify_env_id"] in line


@pytest.mark.parametrize("why", ["false", "no provenance", "no tasks"])
def test_a_cross_task_check_nothing_backs_is_reported_as_not_done(spec, validate, why):
    if why == "false":
        spec["provenance"]["cross_task_verified"] = False
    elif why == "no provenance":
        del spec["provenance"]
    else:
        del spec["tasks"]
    proc = validate(spec)
    assert proc.returncode == 0, proc.stderr
    assert "cross-task check: NOT DONE" in proc.stdout
    assert validate(spec, "--strict").returncode == 1


# Slots whose meaning depends on the task.

def flat(spec: dict, slot: str, notes: str) -> dict:
    spec["state"] = {"observation": {"dim": 7, "dtype": "float64", "notes": notes,
                                     "layout": ["hand_pos:3", slot]}}
    return spec


def test_a_task_slot_needs_no_single_quaternion_order(spec, validate):
    notes = "task_obj_quat: wxyz on task_0, xyzw on task_1, zeros on the rest."
    proc = validate(flat(spec, "task_obj_quat:4", notes), "--strict")
    assert proc.returncode == 0, proc.stderr


@pytest.mark.parametrize("notes", ["", "task_obj_quat_wxyz is another slot."])
def test_a_task_slot_its_notes_do_not_explain_is_rejected(spec, validate, notes):
    proc = validate(flat(spec, "task_obj_quat:4", notes))
    assert proc.returncode == 1
    assert "state.observation" in proc.stderr and "task_obj_quat" in proc.stderr


def test_any_other_quaternion_still_has_to_state_its_order(spec, validate):
    proc = validate(flat(spec, "obj_quat:4", "obj_quat: wxyz."))
    assert "WARN state.observation" in proc.stderr


# ------------------------------------------------- the documented install line

def test_the_documented_install_line_adds_no_rendered_check_finding(tmp_path):
    text = (ASSETS.parent / "references" / "smoke-tests.md").read_text()
    [line] = [ln for ln in text.splitlines() if ln.startswith("RUN ")]
    (tmp_path / "docker").mkdir()

    def findings(install):
        (tmp_path / "docker/Dockerfile").write_text(f"{install}\n# <<<EXTENSION_INSERT_ABOVE>>>\n")
        proc = run_cli("skills/dockerize-repo/scripts/check_rendered.py", tmp_path)
        return [ln for ln in proc.stdout.splitlines()
                if "docker/Dockerfile" in ln and not ln.startswith("[ok]")]

    assert findings(line) == []
    assert findings(line.replace(" --index-strategy unsafe-best-match", ""))  # it did look


# ------------------------------------------------- the IL/RL probes, run as documented

IL_VS_RL = (ASSETS.parent / "references" / "il-vs-rl.md").read_text()
FILLER = "".join(f"        self.space.step(1 / {n})\n" for n in range(30))


def _probe(cmd: str, repo: Path) -> str:
    cmd = cmd.replace("<pkg>", "pkg")
    proc = subprocess.run(["bash", "-c", cmd], cwd=repo, capture_output=True, text=True,
                          timeout=60, env={**os.environ, "CLAUDE_PLUGIN_ROOT": str(PLUGIN_ROOT)})
    return proc.stdout


@pytest.fixture
def bench(tmp_path):
    """A gymnasium package whose step() is long and which registers with a bare `register(`."""
    def make(ret: str) -> Path:
        (tmp_path / "pkg").mkdir()
        (tmp_path / "pkg" / "__init__.py").write_text(
            "from gymnasium.envs.registration import register\n\n"
            'register(id="pkg/Push-v0", entry_point="pkg.env:PushEnv", max_episode_steps=300)\n')
        (tmp_path / "pkg" / "env.py").write_text(
            "class PushEnv:\n    def step(self, action):\n" + FILLER
            + "        reward = self.coverage()\n"
            + "        observation, info = self.get_obs(), {}\n"
            + f"        return {ret}\n")
        return tmp_path
    return make


@pytest.mark.parametrize("ret,hit", [
    ("observation, reward, reward > 0.95, False, info", True),
    ("observation, reward, reward > 0.95, info", True),
    ("self.state.replace(obs=observation, reward=reward, done=reward > 0.95)", True),
    ("dm_env.TimeStep(dm_env.StepType.MID, reward, 1.0, observation)", True),
    ("dm_env.transition(reward=1.0, observation=observation)", True),
    ("observation", False),
])
def test_the_main_criterion_finds_a_reward_however_long_step_is(bench, ret, hit):
    block = IL_VS_RL.split("## Main criterion")[1].split("```bash\n")[1].split("```")[0]
    assert bool(_probe(block, bench(ret)).strip()) is hit


def test_signal_1_finds_a_bare_register_call(bench):
    row = next(ln for ln in IL_VS_RL.splitlines() if ln.startswith("| 1 |"))
    cmd = row.split("`")[1].replace("\\|", "|")
    assert "pkg/__init__.py" in _probe(cmd, bench("observation"))

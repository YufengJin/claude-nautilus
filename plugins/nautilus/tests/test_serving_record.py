"""serve-policy/assets/policy_server.py: the serving record of a server still running."""

from __future__ import annotations

import importlib.util
import json
import sys
import threading
import types
from pathlib import Path

import numpy as np
import pytest

SCAFFOLD = Path(__file__).resolve().parents[1] / "skills/serve-policy/assets/policy_server.py"
WIRE_NAMES = ("ActionSpec", "BasePolicy", "CameraSpec", "Capabilities", "ClientHello",
              "LanguageSpec", "Observation", "ObsSpec", "PolicyInfo", "PolicyServer",
              "ResetRequest", "StateSpec")


@pytest.fixture
def server(monkeypatch):
    """The scaffold as a module, over a stand-in wire library."""
    wire = types.SimpleNamespace(**{name: type(name, (), {}) for name in WIRE_NAMES})
    monkeypatch.setitem(sys.modules, "policy_websocket", wire)
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.setattr(sys, "dont_write_bytecode", True)
    spec = importlib.util.spec_from_file_location("policy_server_scaffold", SCAFFOLD)
    server = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(server)
    return server


def test_a_running_servers_record_counts_what_it_has_served(tmp_path, server):
    """The library closes a shared policy only when the server stops, so a
    record that waits for `close()` reads 0 inferences after a served probe."""
    inner = types.SimpleNamespace(spec=lambda hello: None, reset=lambda request: {},
                                  get_action=lambda obs: None)
    path = tmp_path / "serving-session.json"
    record = server.ServingRecord(inner, path)

    def counts():
        doc = json.loads(path.read_text())
        assert (doc["latency_ms"]["p50"] is None) == (doc["inferences"] == 0)
        assert doc["latency_ms"]["max"] == (
            round(max(record._latencies), 3) if record._latencies else None)
        return doc["sessions"], doc["episodes"], doc["inferences"]

    assert counts() == (0, 0, 0)
    record.spec(None)
    assert counts() == (1, 0, 0)
    record.reset()
    assert counts() == (1, 1, 0)
    for served in (1, 2, 3):
        record.get_action(None)
        assert counts() == (1, 1, served)


def test_concurrent_calls_leave_a_whole_record_that_never_goes_back(tmp_path, server):
    """`max_workers > 1` runs calls in parallel, and the record is read while they run."""
    path = tmp_path / "serving-session.json"
    record = server.ServingRecord(types.SimpleNamespace(get_action=lambda obs: None), path)
    workers = [threading.Thread(target=lambda: [record.get_action(None) for _ in range(500)])
               for _ in range(4)]
    for worker in workers:
        worker.start()
    seen = [0]
    while any(worker.is_alive() for worker in workers):
        seen.append(json.loads(path.read_text())["inferences"])
    assert seen == sorted(seen)
    assert json.loads(path.read_text())["inferences"] == 2000


def test_the_models_inputs_are_kept_only_when_asked_and_only_the_first_calls(
        tmp_path, server, monkeypatch):
    """The Images and State criteria compare the array the model receives; the
    served file keeps it itself, so producing that evidence changes no code."""
    frame = np.arange(12, dtype=np.uint8).reshape(2, 2, 3)
    state = np.array([0.5, -1.0], dtype=np.float32)
    server.save_model_input(image=frame, state=state)  # no flag: nothing anywhere
    assert list(tmp_path.iterdir()) == []

    served = {}

    class Server:
        def __init__(self, policy, **kw): served.update(kw)
        def serve_forever(self):
            for _ in range(server.SAVED_CALLS + 5):
                server.save_model_input(image=frame, state=state, task="pick it up")

    monkeypatch.setattr(server, "Policy", lambda *a, **k: None)
    monkeypatch.setattr(server, "PolicyServer", Server)
    out = tmp_path / "model-inputs"
    monkeypatch.setattr(sys, "argv", ["policy_server.py", "--save-model-inputs", str(out),
                                      "--serving-record", str(tmp_path / "record.json")])
    server.main()

    saved = sorted(out.iterdir())
    assert len(saved) == server.SAVED_CALLS
    with np.load(saved[0]) as first:
        assert first["image"].tobytes() == frame.tobytes() and first["image"].shape == (2, 2, 3)
        assert first["state"].tolist() == state.tolist() and str(first["task"]) == "pick it up"


def _serve(server, monkeypatch, argv, calls):
    """Run `main()` with `argv`, the server making `calls()` instead of serving."""
    class Server:
        def __init__(self, policy, **kw): pass
        def serve_forever(self): calls()

    monkeypatch.setattr(server, "Policy", lambda *a, **k: None)
    monkeypatch.setattr(server, "PolicyServer", Server)
    monkeypatch.setattr(sys, "argv", ["policy_server.py", *argv])
    server.main()


def test_a_relative_save_path_is_inside_the_repository_wherever_the_server_starts(
        tmp_path, server, monkeypatch):
    """The served file runs from the host or from its compose container, where the
    repository is mounted elsewhere; a path relative to the repository lands in the
    same run directory either way."""
    repo, elsewhere = tmp_path / "repo", tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.setattr(server, "_REPO_ROOT", repo)
    monkeypatch.chdir(elsewhere)
    rel = ".nautilus/cross-eval/run/model-inputs"
    _serve(server, monkeypatch, ["--save-model-inputs", rel,
                                 "--serving-record", str(tmp_path / "record.json")],
           lambda: server.save_model_input(state=np.zeros(2, np.float32)))
    assert len(list((repo / rel).iterdir())) == 1
    assert list(elsewhere.iterdir()) == []


def test_an_input_numpy_cannot_take_never_breaks_the_call(tmp_path, server, monkeypatch):
    """A model input that is not a numpy array (a CUDA tensor) is not saved, and
    `get_action` still returns."""
    class CudaTensor:
        def __array__(self, *a, **k):
            raise TypeError("can't convert cuda:0 device type tensor to numpy")

    monkeypatch.setattr(server, "_saved_dir", tmp_path)
    obs = types.SimpleNamespace(frame=lambda key: CudaTensor(), task=lambda: "pick it up",
                                state={"state": np.zeros((1, 1, 2), np.float32)})
    chunk = server.Policy.get_action(object.__new__(server.Policy), obs)
    assert chunk.shape == (server.HORIZON, server.ACTION_DIM)
    assert list(tmp_path.iterdir()) == []


def test_each_saved_call_names_its_session_and_request(tmp_path, server, monkeypatch):
    """The probe and the client share one server; the files say whose call each is."""
    monkeypatch.setattr(server, "_saved_dir", tmp_path / "model-inputs")
    inner = types.SimpleNamespace(
        spec=lambda hello: None,
        get_action=lambda obs: server.save_model_input(state=np.zeros(2, np.float32)))
    record = server.ServingRecord(inner, tmp_path / "serving-session.json")
    record.spec(None)  # the probe: one call
    record.get_action(None)
    record.spec(None)  # the client: two calls
    record.get_action(None)
    record.get_action(None)
    names = sorted(p.name for p in (tmp_path / "model-inputs").iterdir())
    assert names == ["000-session1-request1.npz", "001-session2-request2.npz",
                     "002-session2-request3.npz"]

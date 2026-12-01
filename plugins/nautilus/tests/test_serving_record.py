"""serve-policy/assets/policy_server.py: the serving record of a server still running."""

from __future__ import annotations

import importlib.util
import json
import sys
import threading
import types
from pathlib import Path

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

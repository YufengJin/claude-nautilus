"""serve-policy/scripts/check_policy_server.py: missing state is refused, not zero-filled."""

from __future__ import annotations

import importlib.util
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1] / "skills" / "serve-policy"


def _check():
    spec = importlib.util.spec_from_file_location(
        "check_policy_server", SKILL / "scripts" / "check_policy_server.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.check


def test_optional_state_is_refused_and_the_scaffold_requires_it(tmp_path):
    scaffold = (SKILL / "assets" / "policy_server.py").read_text()

    def state_errors(text):
        path = tmp_path / "policy_server.py"
        path.write_text(text)
        return [e for e in _check()(path)[0] if "StateSpec(required=False)" in e]

    assert state_errors(scaffold) == []
    relaxed = scaffold.replace("layout=None,\n                    required=True,",
                               "layout=None,\n                    required=False,")
    assert relaxed != scaffold
    assert len(state_errors(relaxed)) == 1

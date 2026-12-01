"""serve-policy/scripts/check_policy_server.py: what the checker refuses, and what it accepts."""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import pytest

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


STATE = re.compile(r'StateSpec\(\n.*?\n                \),', re.DOTALL)
ACTION_LAYOUT = 'layout=("joint_pos_rad:6", "gripper_0closed_1open:1"),'


def _filled() -> str:
    """The scaffold with every slot filled in."""
    text = (SKILL / "assets" / "policy_server.py").read_text()
    text = STATE.sub(
        'StateSpec(source="proprio", dim=8, dtype=np.dtype("<f4"),'
        ' layout=("joint_pos:7", "gripper:1"), required=True),', text)
    assert text.count("layout=None,") == 1  # what is left is the ActionSpec's
    text = text.replace("layout=None,", ACTION_LAYOUT)
    text = re.sub(r"[ ]*# TODO\(nautilus\).*", "", text)
    for slot in ("TODO(nautilus): policy name", "TODO(nautilus): one line naming the checkpoint",
                 "TODO(nautilus): load the model", '"TODO(nautilus)"'):
        assert slot in text
        text = text.replace(slot, '"toy"' if slot.startswith('"') else "toy")
    return text


def _errors(tmp_path, text: str) -> list[str]:
    path = tmp_path / "policy_server.py"
    path.write_text(text)
    return _check()(path)[0]


def test_the_scaffold_is_complete_once_every_slot_is_filled(tmp_path):
    assert _errors(tmp_path, _filled()) == []


@pytest.mark.parametrize("call, finding", [
    ('StateSpec("proprio", 8, np.dtype("<f4"), 1, ("joint_pos:8",), False)',
     "StateSpec(required=False)"),
    ('policy_websocket.StateSpec(source="proprio", dim=8, dtype=np.dtype("<f4"),'
     ' layout=("joint_pos:8",), required=False)', "StateSpec(required=False)"),
    ('policy_websocket.StateSpec(source="proprio", dim=8, dtype=np.dtype("<f4"))',
     "StateSpec does not state layout"),
    ('StateSpec(source="proprio", dim=8, dtype=np.dtype("<f4"), layout=None)',
     "StateSpec does not state layout"),
    ('StateSpec("proprio", 8, np.dtype("<f4"), 1, None)', "StateSpec does not state layout"),
])
def test_a_spec_field_is_checked_however_the_call_is_written(tmp_path, call, finding):
    text = _filled()
    state = re.search(r"StateSpec\(source=.*?required=True\)", text).group(0)
    errors = _errors(tmp_path, text.replace(state, call))
    assert [finding in e for e in errors] == [True]


@pytest.mark.parametrize("layout", ["", "layout=None,"])
def test_an_action_without_slots_is_refused(tmp_path, layout):
    """`layout` is the only field that can carry each action dimension's unit."""
    errors = _errors(tmp_path, _filled().replace(ACTION_LAYOUT, layout))
    assert ["ActionSpec does not state layout" in e for e in errors] == [True]


def test_names_qualified_by_their_module_are_recognised(tmp_path):
    text = re.sub(r"\b(BasePolicy|PolicyServer)(?=\)|\()", r"policy_websocket.\1", _filled())
    assert "class Policy(policy_websocket.BasePolicy)" in text
    assert "policy_websocket.PolicyServer(\n" in text
    assert _errors(tmp_path, text) == []

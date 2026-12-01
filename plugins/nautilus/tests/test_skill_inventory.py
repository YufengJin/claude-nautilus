"""The router's skill inventory: its gate, and the trigger each clause is cut from."""
from __future__ import annotations

import shutil
import subprocess
import sys

import pytest

from cli_helpers import PLUGIN_ROOT

SCRIPT = "skills/nautilus-router/scripts/skill_inventory.py"


@pytest.fixture
def plugin(tmp_path):
    root = tmp_path / "plugin"
    (root / ".codex-plugin").mkdir(parents=True)
    for skill in PLUGIN_ROOT.glob("skills/*/SKILL.md"):
        target = root / skill.relative_to(PLUGIN_ROOT)
        target.parent.mkdir(parents=True)
        shutil.copy(skill, target)
    (root / SCRIPT).parent.mkdir()
    shutil.copy(PLUGIN_ROOT / SCRIPT, root / SCRIPT)
    return root


def inventory(plugin, mode, *args):
    return subprocess.run(
        [sys.executable, str(plugin / SCRIPT), mode,
         str(plugin / "skills/nautilus-router/SKILL.md"), *args],
        capture_output=True, text=True, timeout=60)


def test_the_gate_passes_on_this_plugin(plugin):
    proc = inventory(plugin, "--check", "--strict")
    assert proc.returncode == 0, proc.stderr


def test_the_gate_refuses_a_description_with_no_use_when(plugin):
    skill = plugin / "skills/cross-eval/SKILL.md"
    _, _, body = skill.read_text().split("---", 2)
    skill.write_text(f"---\nname: cross-eval\ndescription: Runs things. Use for scores.\n---{body}")
    # The block is fresh, so the missing trigger is the only thing left to refuse.
    assert inventory(plugin, "--write").returncode == 0
    proc = inventory(plugin, "--check", "--strict")
    assert proc.returncode == 1
    assert "cross-eval" in proc.stderr and "Use when" in proc.stderr

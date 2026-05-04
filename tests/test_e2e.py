"""Section G — end-to-end /nautilus:train tests with parallel monitor subagent.

These are container + harness dependent: they spawn (or attach to) a running
policy container, drive the train-generator subagent, and verify the monitor's
report. Default skipped — opt in via:

    pytest tests/test_e2e.py -m e2e \
        --policy-image yufengjin/openpi-serve:latest \
        --benchmark-image yufengjin/maniskill:latest

The harness is intentionally minimal here. The train-generator subagent runs
as the actual nautilus subagent via the Claude Code Agent tool; in standalone
pytest we inject a lightweight driver that calls the L4 scripts in the same
order the subagent would.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN_ROOT / "scripts" / "train-generator"))
sys.path.insert(0, str(PLUGIN_ROOT / "tests" / "helpers"))


def _docker_available() -> bool:
    return shutil.which("docker") is not None and (
        subprocess.run(["docker", "info"], capture_output=True, check=False).returncode == 0
    )


pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(not _docker_available(), reason="docker not available"),
]


@pytest.fixture
def driver():
    """Return a callable that emulates the train-generator subagent flow on the
    L4 scripts. Real subagent dispatch is via Claude Code's Agent tool; this
    driver covers the structural side-effects."""
    import capture_dataset_spec as cds
    import capture_policy_training as cpt
    import render_train_script as rts
    import run_smoke as rs

    def _drive(*, policy_spec_path, dataset_spec, repo_path, container, max_steps=8):
        # Phase 1 — render
        with open(policy_spec_path) as f:
            policy_spec = json.load(f)
        rendered = repo_path / "scripts" / f"train_{dataset_spec['name']}.py"
        rts.render(policy_spec, dataset_spec, repo_path, out_path=rendered)

        # Phase 2 — smoke
        result = rs.run_smoke(
            container=container,
            framework=policy_spec["training"]["framework"],
            entry_script_in_container=str(rendered),
            max_steps=max_steps,
        )
        return {"render_path": str(rendered), "smoke_result": result.__dict__}

    return _drive


@pytest.mark.parametrize("benchmark", ["libero", "maniskill", "robocasa"])
def test_e2e_openpi_benchmark_native(benchmark, fixtures_dir, driver, tmp_path):
    """Mode A — verified benchmark + openpi.

    Requires:
    - openpi-serve container running with policy.training spec captured
    - benchmark image's package installed in that container OR a multi-image setup
    - dataset already downloaded inside the container
    """
    pytest.skip(f"requires running openpi+benchmark={benchmark} container — manual gate")


def test_e2e_openpi_lerobot_aloha(fixtures_dir, driver, tmp_path):
    """Mode B — LeRobot HF dataset."""
    pytest.skip("requires running openpi container with lerobot installed — manual gate")


def test_e2e_openpi_dexteroushands_reject(fixtures_dir, tmp_path):
    """Mode A reject path — dexteroushands has no offline dataset.

    The train-generator should bail in Phase 0 with a clear message; no render
    file should be produced; receipt either absent or marks 'rejected'.
    """
    pytest.skip("requires subagent harness to invoke /nautilus:train — manual gate")


def test_e2e_lerobot_repo_404(fixtures_dir, tmp_path):
    """Mode B fail — wrong repo_id."""
    pytest.skip("requires container with lerobot installed — manual gate")


def test_e2e_idempotent(fixtures_dir, driver, tmp_path):
    """Second run reuses captured specs; total wall-time should drop significantly."""
    pytest.skip("requires running policy+benchmark stack — manual gate")

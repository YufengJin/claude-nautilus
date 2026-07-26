"""Unit tests for the two env-generator defects that only showed up at run time.

Neither needs Docker: one is a name derivation, the other is a string of
Dockerfile lines, and both were wrong for months because nothing looked at them
outside a live build.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN_ROOT / "lib" / "env-generator"))

import render_base as rb  # noqa: E402
import smoke_test as st  # noqa: E402


# --------------------------------------------------------------- container name

def make_repo(tmp_path: Path, *, dir_name: str, compose_name: str | None,
              probe_project: str | None) -> Path:
    repo = tmp_path / dir_name
    repo.mkdir(parents=True)
    if compose_name is not None:
        (repo / "docker").mkdir()
        (repo / "docker" / "docker-compose.headless.yaml").write_text(
            "services:\n  app:\n    image: x:local\n"
            f"    container_name: {compose_name}\n"
        )
    if probe_project is not None:
        (repo / ".nautilus").mkdir()
        (repo / ".nautilus" / "probe.json").write_text(
            json.dumps({"project_name": probe_project})
        )
    return repo


def test_container_name_comes_from_the_compose_file(tmp_path):
    """The regression: `pyproject.toml`'s `[project] name` wins over the
    directory name when the compose file is rendered, so a name recomputed from
    the directory points at a container that does not exist -- and the probe
    then reports `container_up: fail` on a container that is running."""
    repo = make_repo(tmp_path, dir_name="demo-repo",
                     compose_name="demo-pkg-headless", probe_project="demo_pkg")
    assert st.derive_container_name(repo) == "demo-pkg-headless"


def test_container_name_falls_back_to_the_captured_project_name(tmp_path):
    repo = make_repo(tmp_path, dir_name="demo-repo",
                     compose_name=None, probe_project="demo_pkg")
    assert st.derive_container_name(repo) == "demo-pkg-headless"


def test_container_name_falls_back_to_the_directory_name(tmp_path):
    repo = make_repo(tmp_path, dir_name="Bare_Repo", compose_name=None, probe_project=None)
    assert st.derive_container_name(repo) == "bare-repo-headless"


def test_container_name_survives_an_unreadable_probe(tmp_path):
    repo = make_repo(tmp_path, dir_name="demo-repo", compose_name=None, probe_project="x")
    (repo / ".nautilus" / "probe.json").write_text("{ truncated")
    assert st.derive_container_name(repo) == "demo-repo-headless"


def test_container_name_honours_an_explicit_compose_file(tmp_path):
    repo = make_repo(tmp_path, dir_name="demo-repo",
                     compose_name="demo-pkg-headless", probe_project=None)
    gui = repo / "docker" / "docker-compose.x11.yaml"
    gui.write_text("services:\n  app:\n    container_name: demo-pkg-gui\n")
    assert st.derive_container_name(repo, gui) == "demo-pkg-gui"


def test_container_name_strips_quotes(tmp_path):
    repo = make_repo(tmp_path, dir_name="r", compose_name='"quoted-headless"',
                     probe_project=None)
    assert st.derive_container_name(repo) == "quoted-headless"


# ------------------------------------------------------------- install block

@pytest.fixture
def probe():
    p = rb.Probe()
    p.project_name = "demo_pkg"
    p.has_pyproject = True
    p.has_uv_lock = True
    return p


def plan_lines(plan, probe):
    return rb._plan_install_block(plan, probe).splitlines()


def test_every_uv_sync_carries_the_index_strategy(probe):
    """Dockerfile.template promises that every resolving uv line carries
    `--index-strategy unsafe-best-match`, and `_legacy_install_block` keeps that
    promise. The plan-driven path did not, so a repo with an install plan --
    which is every repo the skill produces -- silently lost it."""
    lines = plan_lines(
        {"installation_steps": [
            {"kind": "uv_sync", "args": ["--frozen", "--no-install-project"]},
            {"kind": "uv_sync", "args": []},
            {"kind": "uv_pip_install", "args": ["torch"]},
        ]},
        probe,
    )
    uv = [ln for ln in lines if ln.startswith("RUN uv ")]
    assert len(uv) == 3
    assert all("--index-strategy unsafe-best-match" in ln for ln in uv), uv


def test_uv_sync_still_gets_active(probe):
    """`--active` makes uv write into the venv the Dockerfile already created
    instead of a nested /build/.venv that later stages cannot see."""
    lines = plan_lines(
        {"installation_steps": [{"kind": "uv_sync", "args": ["--frozen"]}]}, probe
    )
    assert any(ln.startswith("RUN uv sync --active --frozen") for ln in lines), lines


def test_an_author_supplied_index_strategy_is_not_duplicated(probe):
    lines = plan_lines(
        {"installation_steps": [
            {"kind": "uv_sync", "args": ["--index-strategy", "first-index"]}
        ]},
        probe,
    )
    line = next(ln for ln in lines if ln.startswith("RUN uv sync"))
    assert line.count("--index-strategy") == 1
    assert "first-index" in line

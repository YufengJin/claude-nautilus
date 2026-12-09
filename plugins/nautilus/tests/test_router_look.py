"""nautilus-router/scripts/look.sh: one bounded look sees every cue the router routes by."""
from __future__ import annotations

import os
import subprocess

import pytest

from cli_helpers import PLUGIN_ROOT

LOOK = PLUGIN_ROOT / "skills/nautilus-router/scripts/look.sh"
FIXTURES = PLUGIN_ROOT.parents[1] / "evals/routing/fixtures"


def look(cwd) -> subprocess.CompletedProcess:
    return subprocess.run(["bash", str(LOOK)], cwd=cwd, capture_output=True, text=True, timeout=60)


def test_one_look_sees_every_marker_the_router_classifies_by(tmp_path):
    dirs = ("ds/data/chunk-000", "ds/meta", "h5", "zr/a.zarr", "hf/models--o--p/snapshots/r",
            "pol/checkpoints/s1", "pol2/out", "pol2/scripts", "bench/pkg/envs", "bench2/tasks",
            "bench2/.nautilus", "openpi", ".hidden/envs")
    for d in dirs:
        (tmp_path / d).mkdir(parents=True)
    for f in [f"ds/data/chunk-000/e{i}.parquet" for i in range(300)] + \
             [f"h5/d{i}.hdf5" for i in range(200)] + \
             ["ds/meta/info.json", "pol2/out/model.safetensors", "pol/checkpoints/s1/m.safetensors",
              "pol2/scripts/policy_server.py", "bench2/.nautilus/benchmark-spec.json"]:
        (tmp_path / f).touch()
    (tmp_path / "bench2/requirements.txt").write_text("mujoco>=3\n")
    (tmp_path / "bench/pyproject.toml").write_text('dependencies = ["sapien"]\n')
    (tmp_path / "pol/README.md").write_text("# flowact\nOfficial code for the paper.\nmore\nmore\nhidden\n")
    (tmp_path / "pol2/readme.rst").write_text("pol2\n====\nA policy.\n")

    proc = look(tmp_path)
    assert proc.returncode == 0 and proc.stderr == ""
    seen = set(proc.stdout.splitlines())
    assert {"openpi/", "pol2/out/"} <= seen  # names, two levels deep
    assert {"./ds/data/chunk-000", "./ds/meta/info.json", "./h5/*.hdf5", "./zr/a.zarr",
            "./hf/models--o--p/snapshots", "./pol/checkpoints", "./pol2/out/*.safetensors",
            "./pol2/scripts/policy_server.py", "./bench/pkg/envs", "./bench2/tasks",
            "./bench2/.nautilus/benchmark-spec.json"} <= seen
    assert {"bench/pyproject.toml", "bench2/requirements.txt"} <= seen
    assert {"== pol/README.md", "Official code for the paper."} <= seen and "hidden" not in seen
    assert {"== pol2/readme.rst", "A policy."} <= seen
    assert not any(".hidden" in line for line in seen)


def test_every_top_level_directory_is_named_beside_one_with_many_subdirectories(tmp_path):
    for i in range(100):
        (tmp_path / f"a-wide/sub{i:03d}").mkdir(parents=True)
    for name in ("b-policy", "c-data", "z-bench"):
        (tmp_path / name).mkdir()
    lines = look(tmp_path).stdout.splitlines()
    assert {"a-wide/", "b-policy/", "c-data/", "z-bench/"} <= set(lines)
    assert sum(line.startswith("a-wide/sub") for line in lines) == 5


def test_the_look_stays_bounded_and_quiet_in_a_large_unreadable_tree(tmp_path):
    for i in range(150):
        (tmp_path / f"r{i}/sub/envs").mkdir(parents=True)
        (tmp_path / f"r{i}/README.md").write_text("# r\nMuJoCo\n" * 20)
    locked = tmp_path / "r0/sub/locked"
    locked.mkdir()
    locked.chmod(0)
    try:
        proc = look(tmp_path)
    finally:
        locked.chmod(0o755)
    assert proc.returncode == 0
    assert proc.stderr == ""
    # Every top-level directory, then bounded sections.
    assert len(proc.stdout.splitlines()) <= 150 + 60 + 60 + 20 + 80


# What the look prints for each routing fixture, and the cue that routes it.
CUES = {
    "c1": ["simrepo/envs/", "simrepo/pyproject.toml"],                    # no docker/: dockerize
    "c2": ["bench/docker/", "./bench/envs"],                              # packaged? no spec yet
    "c3": ["policy/docker/", "./policy/checkpoints"],                     # serve-policy
    "c4": ["./benchmark/.nautilus/benchmark-spec.json", "./policy/scripts/policy_server.py"],
    "c5": ["./data/*.hdf5", "./policy/checkpoints", "A vision-language-action policy. Inference only in this repo."],
    "c6": ["./benchmarks/libero-lite/demos/*.hdf5", "./benchmarks/maniskill-lite/demos/*.hdf5",
           "Robot manipulation benchmark on MuJoCo. Demonstrations are in `demos/` (HDF5).",
           "Robot manipulation benchmark on SAPIEN. Demonstrations are in `demos/` (HDF5).",
           "Official code for the FlowAct paper. Pretraining only: the paper reports simulator results,"],
}


@pytest.mark.parametrize("case", sorted(CUES))
def test_each_routing_fixture_shows_the_cue_that_routes_it(case):
    if not FIXTURES.is_dir():
        pytest.skip("the routing fixtures are not in this checkout")
    proc = look(FIXTURES / case)
    assert proc.returncode == 0 and proc.stderr == ""
    lines = proc.stdout.splitlines()
    assert [cue for cue in CUES[case] if cue not in lines] == []
    if case == "c1":
        assert not any("docker" in line for line in lines)
    if case == "c6":  # a paper's code, not a checkpoint: no trainable artefact to serve
        assert not any("checkpoints" in line or "safetensors" in line for line in lines)

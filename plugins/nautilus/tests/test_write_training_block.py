"""train-policy/scripts/write_training_block.py, with a fake `docker exec` that runs the probe here."""
from __future__ import annotations

import json
import shutil
import sys

import jsonschema
import pytest

from cli_helpers import FakeBin, run_cli

SCRIPT = "skills/train-policy/scripts/write_training_block.py"
FACTORY = "fakepi.training.train.make_dataloader"

GOOD_LOADER = """
import numpy as np

def make_dataloader():
    print("loading shards")
    yield {"obs": {"image": np.zeros((8, 3, 32, 32), "float32")},
           "action": np.zeros((8, 10, 7), "float64")}
"""


class Case:
    def __init__(self, tmp_path, fixtures_dir):
        self.repo = tmp_path / "repo"
        shutil.copytree(fixtures_dir / "fake_repo", self.repo)
        self.entry = self.repo / "src/fakepi/training/train.py"
        self.entry.write_text(GOOD_LOADER)
        self.spec = tmp_path / "policy.json"
        shutil.copy(fixtures_dir / "policy_openpi_no_training.json", self.spec)
        self.fake = FakeBin(tmp_path)
        # `docker exec ... python3 <args>` runs <args> with the repo importable.
        self.fake.add("docker", f"""
while [ "$1" != python3 ]; do shift; done; shift
cd '{self.repo}' && PYTHONPATH='{self.repo}/src:{self.repo}' exec '{sys.executable}' "$@" """)

    def run(self, *flags):
        """Return (exit code, the JSON object that is the whole of stdout)."""
        proc = run_cli(SCRIPT, "--repo-root", self.repo, "--spec", self.spec, "--container", "pi-serve",
                       "--framework", "pytorch", *flags, env=self.fake.env())
        try:
            out = json.loads(proc.stdout)
        except ValueError:
            out = None
        assert isinstance(out, dict), f"stdout is not one JSON object: {proc.stdout!r}\n{proc.stderr}"
        return proc.returncode, out


@pytest.fixture
def case(tmp_path, fixtures_dir):
    return Case(tmp_path, fixtures_dir)


# ------------------------------------------------------------------ written

def test_the_block_is_discovered_probed_and_merged(case, policy_schema_path):
    before = json.loads(case.spec.read_text())
    code, out = case.run()
    assert (code, out["ok"]) == (0, True)
    spec = json.loads(case.spec.read_text())
    training = spec.pop("training")
    assert spec == before, "only `training` may change"
    assert training["entry_script"] == "src/fakepi/training/train.py"
    assert training["dataloader_factory"] == FACTORY
    assert training["framework"] == "pytorch"
    schema = json.loads(policy_schema_path.read_text())
    jsonschema.validate(training, {**schema, **schema["properties"]["training"]})
    (call,) = [c for c in case.fake.calls() if c.startswith("docker ")]
    assert call.startswith("docker exec ") and " pi-serve " in call


def test_optional_fields_stay_inside_the_schema(case, policy_schema_path):
    code, _ = case.run("--config-schema", "fakepi.Config", "--policy-class", "fakepi.Policy",
                       "--sys-path", "/w/a", "--sys-path", "/w/b",
                       "--pre-argv=--ckpt_dir", "--pre-argv", "/tmp/c")
    training = json.loads(case.spec.read_text())["training"]
    assert code == 0
    assert training["config_schema"] == "fakepi.Config"
    assert training["policy_class"] == "fakepi.Policy"
    assert training["sys_paths"] == ["/w/a", "/w/b"]
    assert training["pre_instantiate_argv"] == ["--ckpt_dir", "/tmp/c"]
    schema = json.loads(policy_schema_path.read_text())
    jsonschema.validate(training, {**schema, **schema["properties"]["training"]})


def test_the_batch_schema_names_every_array_in_the_real_batch(case):
    case.run()
    schema = json.loads(case.spec.read_text())["training"]["batch_schema"]
    assert {k: v["dtype"] for k, v in schema.items()} == {"obs.image": "float32", "action": "float64"}


def test_the_batch_schema_keeps_each_arrays_rank_and_trailing_dims(case):
    case.run()
    schema = json.loads(case.spec.read_text())["training"]["batch_schema"]
    assert {k: (len(v["shape"]), v["shape"][1:]) for k, v in schema.items()} == {
        "obs.image": (4, [3, 32, 32]), "action": (3, [10, 7])}


@pytest.mark.parametrize("batch, structure", [
    ("{'obs': {'state': np.zeros((8, 7))}}", "nested"),
    ("{'obs.state': np.zeros((8, 7))}", None),
])
def test_the_block_says_whether_the_batch_is_nested(case, batch, structure):
    case.entry.write_text(f"import numpy as np\ndef make_dataloader():\n    yield {batch}\n")
    case.run()
    training = json.loads(case.spec.read_text())["training"]
    assert list(training["batch_schema"]) == ["obs.state"]
    assert training.get("batch_structure") == structure


def test_the_probe_runs_under_the_declared_paths_and_argv(case):
    extra = case.repo.parent / "extra"
    extra.mkdir()
    (extra / "internal_pkg.py").write_text("")
    case.entry.write_text(
        "import argparse, internal_pkg\n"
        "def make_dataloader():\n"
        "    p = argparse.ArgumentParser()\n"
        "    p.add_argument('--ckpt_dir', required=True)\n"
        "    return [{p.parse_args().ckpt_dir: 1}]\n")
    code, out = case.run("--sys-path", extra, "--pre-argv=--ckpt_dir", "--pre-argv", "x")
    assert code == 0, out
    assert list(out["training"]["batch_schema"]) == ["x"]


# ------------------------------------------------------------ already there

def test_an_existing_block_is_kept_until_forced(case, fixtures_dir):
    shutil.copy(fixtures_dir / "policy_openpi_with_training.json", case.spec)
    before = case.spec.read_bytes()
    code, out = case.run()
    assert (code, out["ok"], out["written"]) == (0, True, False)
    assert "--force" in out["note"]
    assert case.spec.read_bytes() == before
    assert out["training"] == json.loads(before)["training"]

    code, out = case.run("--force")
    assert (code, out["written"]) == (0, True)
    assert json.loads(case.spec.read_text())["training"]["dataloader_factory"] == FACTORY


# ------------------------------------------------------- exit 2: the container

@pytest.mark.parametrize("source, message", [
    ("def make_dataloader():\n    raise ValueError('no shards under /data')\n", "no shards under /data"),
    ("import absent_package_xyz\ndef make_dataloader():\n    return [1]\n", "absent_package_xyz"),
    ("import sys\ndef make_dataloader():\n    sys.exit('need --ckpt_dir')\n", "need --ckpt_dir"),
    ("def make_dataloader():\n    return [(1, 2)]\n", "tuple"),
    ("def make_dataloader():\n    return [{}]\n", "empty"),
    # dotted paths could not name these two arrays apart, nor be nested again
    ("def make_dataloader():\n    return [{'a.b': 1, 'a': {'b': 2}}]\n", "dot"),
], ids=["factory-raises", "import-fails", "factory-exits", "batch-has-no-keys", "batch-is-empty",
        "nested-batch-has-dotted-keys"])
def test_a_failed_probe_exits_2_with_the_containers_own_message(case, source, message):
    case.entry.write_text(source)
    before = case.spec.read_bytes()
    code, out = case.run()
    assert (code, out["ok"]) == (2, False)
    assert message in out["error"]
    assert case.spec.read_bytes() == before


@pytest.mark.parametrize("body, flags, message", [
    ("echo 'Error: No such container: pi-serve' >&2; exit 1", (), "No such container: pi-serve"),
    ("exec sleep 30", ("--timeout-s", "1"), "timed out"),
], ids=["no-such-container", "timeout"])
def test_an_unreachable_container_exits_2(case, body, flags, message):
    case.fake.add("docker", body)
    before = case.spec.read_bytes()
    code, out = case.run(*flags)
    assert (code, out["ok"]) == (2, False)
    assert message in out["error"]
    assert case.spec.read_bytes() == before


# --------------------------------------------------- exit 3: ask, never guess

def test_several_candidates_are_listed_and_none_is_chosen(case):
    before = case.spec.read_bytes()
    code, out = case.run("--entry-script", "scripts/train.py")
    assert (code, out["ok"]) == (3, False)
    assert set(out["candidates"]) == {
        "scripts.train.make_loader", "scripts.train.build_dataloader", "scripts.train.get_data_iterator"}
    assert case.spec.read_bytes() == before
    assert case.fake.calls() == []


def test_the_answer_to_an_ambiguity_is_used_as_given(case):
    (case.repo / "scripts/train.py").write_text(
        "def make_loader():\n    raise SystemExit('wrong factory')\n"
        "def build_dataloader():\n    return [{'x': 1}]\n")
    code, _ = case.run("--entry-script", "scripts/train.py", "--factory", "scripts.train.build_dataloader")
    training = json.loads(case.spec.read_text())["training"]
    assert code == 0
    assert training["dataloader_factory"] == "scripts.train.build_dataloader"
    assert training["entry_script"] == "scripts/train.py"


@pytest.mark.parametrize("problem", ["no-factory", "no-such-entry", "no-entry-found", "no-spec"])
def test_whatever_cannot_be_resolved_exits_3_before_the_container(case, problem):
    flags = []
    if problem == "no-factory":
        flags = ["--entry-script", "train.py"]
    elif problem == "no-such-entry":
        flags = ["--entry-script", "scripts/absent.py"]
    elif problem == "no-entry-found":
        shutil.rmtree(case.repo)
        case.repo.mkdir()
    else:
        case.spec.unlink()
    before = case.spec.read_bytes() if case.spec.exists() else None
    code, out = case.run(*flags)
    assert (code, out["ok"]) == (3, False)
    assert out["error"]
    assert (case.spec.read_bytes() if case.spec.exists() else None) == before
    assert case.fake.calls() == []


def test_entry_scripts_of_equal_rank_are_a_question_not_a_pick(case):
    shutil.rmtree(case.repo / "src")
    (case.repo / "scripts/train.py").unlink()
    for name in ("train_a.py", "train_b.py"):
        (case.repo / "scripts" / name).write_text(GOOD_LOADER)
    code, out = case.run()
    assert (code, out["ok"]) == (3, False)
    assert "train_a.py" in out["error"] and "train_b.py" in out["error"]
    assert case.fake.calls() == []


@pytest.mark.parametrize("problem", ["entry-outside-repo", "entry-links-outside-repo",
                                     "spec-not-json", "spec-not-an-object"])
def test_unusable_input_is_still_answered_in_json(case, problem):
    flags = []
    if problem == "entry-outside-repo":
        (case.repo.parent / "train.py").write_text(GOOD_LOADER)
        flags = ["--entry-script", "../train.py"]
    elif problem == "entry-links-outside-repo":
        (case.repo.parent / "train.py").write_text(GOOD_LOADER)
        case.entry.unlink()
        case.entry.symlink_to(case.repo.parent / "train.py")
    else:
        case.spec.write_text("{,}" if problem == "spec-not-json" else "[]")
    code, out = case.run(*flags)
    assert (code, out["ok"]) == (3, False)
    assert case.fake.calls() == []

"""Section E — capture_policy_training tests (unit only; container probe tested in e2e)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN_ROOT / "scripts" / "train-generator"))

import capture_policy_training as cpt  # noqa: E402


# E.1 entry-script priority — src/<pkg>/training/train.py wins over scripts/train.py wins over train.py
def test_find_entry_script_priority(fixtures_dir):
    entry = cpt.find_entry_script(fixtures_dir / "fake_repo")
    rel = entry.relative_to(fixtures_dir / "fake_repo")
    assert str(rel) == "src/fakepi/training/train.py"


# E.2 entry-script not found
def test_find_entry_script_none_found(tmp_path):
    (tmp_path / "README.md").write_text("# nothing")
    with pytest.raises(cpt.EntryScriptNotFound):
        cpt.find_entry_script(tmp_path)


# E.3 dataloader factory grep — single canonical name
def test_find_dataloader_factory_grep(fixtures_dir):
    entry = fixtures_dir / "fake_repo" / "src/fakepi/training/train.py"
    cands = cpt.find_dataloader_factory_candidates(entry)
    assert cands == ["make_dataloader"]


# E.4 dataloader factory grep — ambiguous (multiple candidates)
def test_find_dataloader_factory_ambiguous(fixtures_dir):
    entry = fixtures_dir / "fake_repo" / "scripts/train.py"
    cands = cpt.find_dataloader_factory_candidates(entry)
    # All three names should be detected
    for expected in ("make_loader", "build_dataloader", "get_data_iterator"):
        assert expected in cands


# E.5 dataloader factory grep — no candidate
def test_find_dataloader_factory_none(fixtures_dir):
    entry = fixtures_dir / "fake_repo" / "train.py"
    cands = cpt.find_dataloader_factory_candidates(entry)
    assert cands == []


# E.5b Bug 7: when repo_root is provided, candidates come back fully dotted
def test_find_dataloader_factory_dotted(fixtures_dir):
    repo = fixtures_dir / "fake_repo"
    entry = repo / "src/fakepi/training/train.py"
    cands = cpt.find_dataloader_factory_candidates(entry, repo_root=repo)
    assert cands == ["fakepi.training.train.make_dataloader"]


def test_find_dataloader_factory_dotted_for_scripts(fixtures_dir):
    repo = fixtures_dir / "fake_repo"
    entry = repo / "scripts/train.py"
    cands = cpt.find_dataloader_factory_candidates(entry, repo_root=repo)
    for expected in (
        "scripts.train.make_loader",
        "scripts.train.build_dataloader",
        "scripts.train.get_data_iterator",
    ):
        assert expected in cands


# E.6 entry_script_to_dotted strips src/ prefix
def test_entry_script_to_dotted_strip_src(fixtures_dir):
    repo = fixtures_dir / "fake_repo"
    entry = repo / "src/fakepi/training/train.py"
    assert cpt.entry_script_to_dotted(entry, repo) == "fakepi.training.train"


# E.7 entry_script_to_dotted on scripts/ keeps prefix
def test_entry_script_to_dotted_keeps_scripts(fixtures_dir):
    repo = fixtures_dir / "fake_repo"
    entry = repo / "scripts/train.py"
    assert cpt.entry_script_to_dotted(entry, repo) == "scripts.train"


# E.8 update_policy_spec — adds training block when missing
def test_update_policy_spec_adds_when_missing(fixtures_dir, tmp_path):
    src = fixtures_dir / "policy_openpi_no_training.json"
    target = tmp_path / "openpi.json"
    target.write_text(src.read_text())
    block = {
        "entry_script": "scripts/train.py",
        "dataloader_factory": "scripts.train.make_dataloader",
        "framework": "pytorch",
        "batch_schema": {"x": {"dtype": "float32", "shape": [None, 7]}},
    }
    assert cpt.update_policy_spec(target, block) is True
    spec = json.loads(target.read_text())
    assert spec["training"]["entry_script"] == "scripts/train.py"


# E.9 update_policy_spec — idempotent (returns False if training already present)
def test_update_policy_spec_idempotent(fixtures_dir, tmp_path):
    src = fixtures_dir / "policy_openpi_with_training.json"
    target = tmp_path / "openpi.json"
    target.write_text(src.read_text())
    block = {"entry_script": "x", "dataloader_factory": "y", "framework": "pytorch", "batch_schema": {}}
    assert cpt.update_policy_spec(target, block) is False
    # Original training block preserved
    spec = json.loads(target.read_text())
    assert spec["training"]["entry_script"] == "scripts/train.py"


# E.10 update_policy_spec — force overwrites
def test_update_policy_spec_force_overwrite(fixtures_dir, tmp_path):
    src = fixtures_dir / "policy_openpi_with_training.json"
    target = tmp_path / "openpi.json"
    target.write_text(src.read_text())
    block = {"entry_script": "new", "dataloader_factory": "y", "framework": "jax", "batch_schema": {}}
    assert cpt.update_policy_spec(target, block, force=True) is True
    spec = json.loads(target.read_text())
    assert spec["training"]["entry_script"] == "new"
    assert spec["training"]["framework"] == "jax"

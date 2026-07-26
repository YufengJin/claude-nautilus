"""Section A — schema validation tests.

Verifies:
- New dataset spec schema accepts both Mode A (benchmark-native) and Mode B (lerobot-hf) fixtures
- New dataset spec schema rejects malformed fixtures (missing required, bad enum, bad pattern)
- Extended policy schema accepts both legacy specs (no training block) and new specs (with training block)
- Extended policy schema rejects bad framework enums
"""
from __future__ import annotations

import copy
import json

import pytest
from jsonschema import Draft7Validator, ValidationError


def _load(path):
    with open(path) as f:
        return json.load(f)


def _validator(schema_path):
    return Draft7Validator(_load(schema_path))


# --- A.1 dataset schema accepts Mode A ---
def test_dataset_schema_valid_mode_a(dataset_schema_path, fixtures_dir):
    v = _validator(dataset_schema_path)
    spec = _load(fixtures_dir / "dataset_maniskill_pickcube.json")
    v.validate(spec)


# --- A.2 dataset schema accepts Mode B ---
def test_dataset_schema_valid_mode_b(dataset_schema_path, fixtures_dir):
    v = _validator(dataset_schema_path)
    spec = _load(fixtures_dir / "dataset_lerobot_aloha.json")
    v.validate(spec)


# --- A.3 missing required field rejected ---
def test_dataset_schema_missing_required(dataset_schema_path, fixtures_dir):
    v = _validator(dataset_schema_path)
    spec = _load(fixtures_dir / "dataset_maniskill_pickcube.json")
    del spec["host_root"]
    with pytest.raises(ValidationError):
        v.validate(spec)


# --- A.4 bad source enum rejected ---
def test_dataset_schema_bad_source_enum(dataset_schema_path, fixtures_dir):
    v = _validator(dataset_schema_path)
    spec = _load(fixtures_dir / "dataset_maniskill_pickcube.json")
    spec["source"] = "kaggle"
    with pytest.raises(ValidationError):
        v.validate(spec)


# --- A.5 mount_point without leading slash rejected ---
def test_dataset_schema_bad_mount_pattern(dataset_schema_path, fixtures_dir):
    v = _validator(dataset_schema_path)
    spec = _load(fixtures_dir / "dataset_maniskill_pickcube.json")
    spec["mount_point"] = "data/maniskill/PickCube-v1"  # missing leading /
    with pytest.raises(ValidationError):
        v.validate(spec)


# --- A.5b host_root accepts ~ and absolute paths but not bare relative ---
def test_dataset_schema_host_root_patterns(dataset_schema_path, fixtures_dir):
    v = _validator(dataset_schema_path)
    spec = _load(fixtures_dir / "dataset_maniskill_pickcube.json")
    for ok in ("~/data/x", "/abs/path", "$HOME/x"):
        spec["host_root"] = ok
        v.validate(spec)
    spec["host_root"] = "relative/no/prefix"
    with pytest.raises(ValidationError):
        v.validate(spec)


# --- A.5c format enum gates choice ---
def test_dataset_schema_bad_format(dataset_schema_path, fixtures_dir):
    v = _validator(dataset_schema_path)
    spec = _load(fixtures_dir / "dataset_maniskill_pickcube.json")
    spec["format"] = "tfds"
    with pytest.raises(ValidationError):
        v.validate(spec)


# --- A.5d schema_version 1 (legacy v1 spec) rejected ---
def test_dataset_schema_v1_rejected(dataset_schema_path, fixtures_dir):
    v = _validator(dataset_schema_path)
    spec = _load(fixtures_dir / "dataset_maniskill_pickcube.json")
    spec["schema_version"] = 1
    with pytest.raises(ValidationError):
        v.validate(spec)


# --- A.6 null leading dim in shape accepted ---
def test_dataset_schema_shape_with_null_dim(dataset_schema_path, fixtures_dir):
    v = _validator(dataset_schema_path)
    spec = _load(fixtures_dir / "dataset_maniskill_pickcube.json")
    # already uses null leading dim; assert validation still passes
    assert spec["batch_schema"]["actions"]["shape"][0] is None
    v.validate(spec)


# --- A.7 dataset name pattern enforced ---
def test_dataset_schema_bad_name_pattern(dataset_schema_path, fixtures_dir):
    v = _validator(dataset_schema_path)
    spec = _load(fixtures_dir / "dataset_maniskill_pickcube.json")
    spec["name"] = "ManiSkill PickCube"  # uppercase + space
    with pytest.raises(ValidationError):
        v.validate(spec)


# --- A.8 mode B linked_benchmark may be null ---
def test_dataset_schema_lerobot_linked_benchmark_null(dataset_schema_path, fixtures_dir):
    v = _validator(dataset_schema_path)
    spec = _load(fixtures_dir / "dataset_lerobot_aloha.json")
    assert spec["linked_benchmark"] is None
    v.validate(spec)


# --- A.9 policy schema is backwards-compatible (no training block) ---
def test_policy_schema_training_optional(policy_schema_path, fixtures_dir):
    v = _validator(policy_schema_path)
    spec = _load(fixtures_dir / "policy_openpi_no_training.json")
    assert "training" not in spec
    v.validate(spec)


# --- A.10 policy schema accepts training block ---
def test_policy_schema_training_block(policy_schema_path, fixtures_dir):
    v = _validator(policy_schema_path)
    spec = _load(fixtures_dir / "policy_openpi_with_training.json")
    assert "training" in spec
    v.validate(spec)


# --- A.11 policy schema rejects bad framework enum ---
def test_policy_schema_training_bad_framework(policy_schema_path, fixtures_dir):
    v = _validator(policy_schema_path)
    spec = _load(fixtures_dir / "policy_openpi_with_training.json")
    spec["training"]["framework"] = "tensorflow"
    with pytest.raises(ValidationError):
        v.validate(spec)


# --- A.12 policy schema training requires entry_script ---
def test_policy_schema_training_missing_entry_script(policy_schema_path, fixtures_dir):
    v = _validator(policy_schema_path)
    spec = _load(fixtures_dir / "policy_openpi_with_training.json")
    del spec["training"]["entry_script"]
    with pytest.raises(ValidationError):
        v.validate(spec)

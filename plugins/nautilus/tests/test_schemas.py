"""train-policy's dataset-spec and policy-spec schemas.

Both dataset modes, and policy specs with and without a training block,
validate; malformed ones are rejected.
"""
from __future__ import annotations

import json

import pytest
import yaml
from jsonschema import Draft7Validator, ValidationError


def _load(path):
    with open(path) as f:
        return json.load(f)


def _validator(schema_path):
    return Draft7Validator(_load(schema_path))


def test_dataset_schema_valid_mode_a(dataset_schema_path, fixtures_dir):
    v = _validator(dataset_schema_path)
    spec = _load(fixtures_dir / "dataset_maniskill_pickcube.json")
    v.validate(spec)


def test_dataset_schema_valid_mode_b(dataset_schema_path, fixtures_dir):
    v = _validator(dataset_schema_path)
    spec = _load(fixtures_dir / "dataset_lerobot_aloha.json")
    v.validate(spec)


def test_dataset_schema_links_to_any_registered_benchmark(
        dataset_schema_path, fixtures_dir, plugin_root):
    v = _validator(dataset_schema_path)
    spec = _load(fixtures_dir / "dataset_maniskill_pickcube.json")
    registry = yaml.safe_load((plugin_root / "mcp/nautilus/data/benchmarks.yaml").read_text())
    for entry in registry["benchmarks"]:
        spec["linked_benchmark"] = entry["name"]
        v.validate(spec)


def test_dataset_schema_missing_required(dataset_schema_path, fixtures_dir):
    v = _validator(dataset_schema_path)
    spec = _load(fixtures_dir / "dataset_maniskill_pickcube.json")
    del spec["host_root"]
    with pytest.raises(ValidationError):
        v.validate(spec)


def test_dataset_schema_bad_source_enum(dataset_schema_path, fixtures_dir):
    v = _validator(dataset_schema_path)
    spec = _load(fixtures_dir / "dataset_maniskill_pickcube.json")
    spec["source"] = "kaggle"
    with pytest.raises(ValidationError):
        v.validate(spec)


def test_dataset_schema_bad_mount_pattern(dataset_schema_path, fixtures_dir):
    v = _validator(dataset_schema_path)
    spec = _load(fixtures_dir / "dataset_maniskill_pickcube.json")
    spec["mount_point"] = "data/maniskill/PickCube-v1"  # missing leading /
    with pytest.raises(ValidationError):
        v.validate(spec)


def test_dataset_schema_host_root_patterns(dataset_schema_path, fixtures_dir):
    v = _validator(dataset_schema_path)
    spec = _load(fixtures_dir / "dataset_maniskill_pickcube.json")
    for ok in ("~/data/x", "/abs/path", "$HOME/x"):
        spec["host_root"] = ok
        v.validate(spec)
    spec["host_root"] = "relative/no/prefix"
    with pytest.raises(ValidationError):
        v.validate(spec)


def test_dataset_schema_bad_format(dataset_schema_path, fixtures_dir):
    v = _validator(dataset_schema_path)
    spec = _load(fixtures_dir / "dataset_maniskill_pickcube.json")
    spec["format"] = "tfds"
    with pytest.raises(ValidationError):
        v.validate(spec)


def test_dataset_schema_v1_rejected(dataset_schema_path, fixtures_dir):
    v = _validator(dataset_schema_path)
    spec = _load(fixtures_dir / "dataset_maniskill_pickcube.json")
    spec["schema_version"] = 1
    with pytest.raises(ValidationError):
        v.validate(spec)


def test_dataset_schema_shape_with_null_dim(dataset_schema_path, fixtures_dir):
    v = _validator(dataset_schema_path)
    spec = _load(fixtures_dir / "dataset_maniskill_pickcube.json")
    # already uses null leading dim; assert validation still passes
    assert spec["batch_schema"]["actions"]["shape"][0] is None
    v.validate(spec)


def test_dataset_schema_bad_name_pattern(dataset_schema_path, fixtures_dir):
    v = _validator(dataset_schema_path)
    spec = _load(fixtures_dir / "dataset_maniskill_pickcube.json")
    spec["name"] = "ManiSkill PickCube"  # uppercase + space
    with pytest.raises(ValidationError):
        v.validate(spec)


def test_dataset_schema_lerobot_linked_benchmark_null(dataset_schema_path, fixtures_dir):
    v = _validator(dataset_schema_path)
    spec = _load(fixtures_dir / "dataset_lerobot_aloha.json")
    assert spec["linked_benchmark"] is None
    v.validate(spec)


def test_policy_schema_training_optional(policy_schema_path, fixtures_dir):
    v = _validator(policy_schema_path)
    spec = _load(fixtures_dir / "policy_openpi_no_training.json")
    assert "training" not in spec
    v.validate(spec)


def test_policy_schema_training_block(policy_schema_path, fixtures_dir):
    v = _validator(policy_schema_path)
    spec = _load(fixtures_dir / "policy_openpi_with_training.json")
    assert "training" in spec
    v.validate(spec)


def test_policy_schema_training_bad_framework(policy_schema_path, fixtures_dir):
    v = _validator(policy_schema_path)
    spec = _load(fixtures_dir / "policy_openpi_with_training.json")
    spec["training"]["framework"] = "tensorflow"
    with pytest.raises(ValidationError):
        v.validate(spec)


def test_policy_schema_training_missing_entry_script(policy_schema_path, fixtures_dir):
    v = _validator(policy_schema_path)
    spec = _load(fixtures_dir / "policy_openpi_with_training.json")
    del spec["training"]["entry_script"]
    with pytest.raises(ValidationError):
        v.validate(spec)

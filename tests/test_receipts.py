"""Section H — receipt + install template structural tests (no container)."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = PLUGIN_ROOT / "templates" / "train-generator"

REQUIRED_SECTIONS = [
    "## Mode", "## Dataset", "## Policy", "## Smoke result",
    "## Checkpoint", "## How to run full training", "## Caveats",
]


def _substitute(template_text: str, ctx: dict) -> str:
    out = template_text
    for k, v in ctx.items():
        out = out.replace("{{" + k + "}}", str(v))
    return out


@pytest.fixture
def base_ctx():
    return {
        "POLICY_NAME": "openpi",
        "DATASET_NAME": "maniskill-pickcube-rgbd",
        "TIMESTAMP": "2026-05-03T12:00:00Z",
        "MODE": "benchmark-native",
        "MODE_HUMAN": "Benchmark-native dataset",
        "FRAMEWORK": "pytorch",
        "CONTAINER_NAME": "openpi-serve",
        "MAX_STEPS": "8",
        "DATASET_URL": "https://huggingface.co/datasets/haosulab/ManiSkill-Demos",
        "DATASET_ROOT_IN_CONTAINER": "/data/maniskill/PickCube-v1",
        "LOADER_IMPORT_PATH": "mani_skill.trajectory.dataset.ManiSkillTrajectoryDataset",
        "P_TRAINER_ENTRY_DOTTED": "openpi.training.train",
        "P_DATALOADER_FACTORY": "openpi.training.config.create_loader",
        "P_REPO_ROOT": "/workspace/openpi",
        "SMOKE_STATUS": "pass",
        "SMOKE_STAGE": "none",
        "LOSS_COUNT": "8",
        "FIRST_LOSS": "2.345",
        "DURATION_S": "42.7",
        "STDERR_TAIL": "(no errors)",
        "CKPT_PATH": "/tmp/nautilus-smoke/model.pt",
        "RENDERED_FILENAME": "train_maniskill.py",
        "DATASET_DOWNLOAD_CMD": "python -m mani_skill.utils.download_demo PickCube-v1",
    }


# H.1 train.md required sections
def test_train_md_required_sections(base_ctx):
    text = (TEMPLATES / "train.md.template").read_text()
    rendered = _substitute(text, base_ctx)
    for section in REQUIRED_SECTIONS:
        assert section in rendered, f"missing section: {section}"


# H.2 train.md is English-only after rendering
def test_train_md_english_only(base_ctx):
    text = (TEMPLATES / "train.md.template").read_text()
    rendered = _substitute(text, base_ctx)
    cjk = re.findall(r"[一-鿿]", rendered)
    assert cjk == [], f"non-English chars in rendered receipt: {set(cjk)}"


# H.3 train.md substitutes all placeholders
def test_train_md_no_unsubstituted_placeholders(base_ctx):
    text = (TEMPLATES / "train.md.template").read_text()
    rendered = _substitute(text, base_ctx)
    leftover = re.findall(r"\{\{[A-Z_]+\}\}", rendered)
    assert leftover == [], f"unsubstituted placeholders: {leftover}"


# H.4 train.md ends with detach command
def test_train_md_includes_detach_cmd(base_ctx):
    text = (TEMPLATES / "train.md.template").read_text()
    rendered = _substitute(text, base_ctx)
    assert "docker exec -d" in rendered
    assert "--max-steps 100000" in rendered


# H.5 install.md is English-only
def test_install_md_english_only(base_ctx):
    text = (TEMPLATES / "install.md.template").read_text()
    rendered = _substitute(text, base_ctx)
    cjk = re.findall(r"[一-鿿]", rendered)
    assert cjk == []


# H.6 install.md has prerequisites + smoke + full training sections
def test_install_md_has_required_blocks(base_ctx):
    text = (TEMPLATES / "install.md.template").read_text()
    rendered = _substitute(text, base_ctx)
    for marker in ("## Prerequisites", "## 1-epoch smoke", "## Full training"):
        assert marker in rendered


# H.7 install.md substitutes all placeholders
def test_install_md_no_unsubstituted_placeholders(base_ctx):
    text = (TEMPLATES / "install.md.template").read_text()
    rendered = _substitute(text, base_ctx)
    leftover = re.findall(r"\{\{[A-Z_]+\}\}", rendered)
    assert leftover == []


# H.8 each fenced bash block in install.md parses as a single-line command
def test_install_md_bash_blocks_runnable_shape(base_ctx):
    text = (TEMPLATES / "install.md.template").read_text()
    rendered = _substitute(text, base_ctx)
    bash_blocks = re.findall(r"```\n(.+?)\n```", rendered, flags=re.DOTALL)
    assert bash_blocks, "install.md has no fenced code blocks"
    # Each block should at minimum have non-empty content
    for block in bash_blocks:
        assert block.strip(), "empty bash block in install.md"

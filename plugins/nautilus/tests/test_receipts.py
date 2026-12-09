"""Section H — train.md receipt template structural tests (no container)."""
from __future__ import annotations

import re
import shlex
import sys
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = PLUGIN_ROOT / "skills" / "train-policy" / "assets"
sys.path.insert(0, str(PLUGIN_ROOT / "lib" / "train-generator"))

import run_smoke as rs  # noqa: E402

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
        "CONTEXT": "subagent",
        "PATH": "A",
        "PATH_EVIDENCE": "1: src/openpi/training/train.py:10; 2: train.py:12; 3: config.py:40",
        "MODE": "benchmark-native",
        "MODE_HUMAN": "Benchmark-native dataset",
        "FRAMEWORK": "pytorch",
        "CONTAINER_NAME": "openpi-serve",
        "MAX_STEPS": "8",
        "DATASET_URL": "https://huggingface.co/datasets/haosulab/ManiSkill-Demos",
        "DATASET_ROOT_IN_CONTAINER": "/data/maniskill/PickCube-v1",
        "FORMAT": "robomimic_hdf5",
        "SOURCE_PIN_OUTCOME": "no registry entry",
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
        "FULL_RUN_COMMAND": shlex.join(rs.assemble_smoke_cmd(
            "pytorch", "/workspace/naut-proj/scripts/finetune.py", max_steps=100000,
            output_dir="/workspace/naut-proj/ckpts/run")),
        "POST_BUILD_INSTALL": "uv pip install 'lerobot[dataset]'",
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


# H.5 the full run is the trainer command the smoke printed, never a probe's, two values changed
def test_train_md_full_run_is_the_command_the_smoke_printed(base_ctx):
    text = (TEMPLATES / "train.md.template").read_text()
    section = text.split("## How to run full training")[1].split("## Caveats")[0]
    assert "the smoke JSON's `command`" in section
    assert '"{{FULL_RUN_COMMAND}} > /tmp/nautilus-train.log 2>&1"' in section
    assert base_ctx["FULL_RUN_COMMAND"] in _substitute(text, base_ctx)


# H.6 an install made in the container after the image build is in the receipt
def test_train_md_names_installs_made_after_the_build(base_ctx):
    rendered = _substitute((TEMPLATES / "train.md.template").read_text(), base_ctx)
    assert base_ctx["POST_BUILD_INSTALL"] in rendered


# Every delegated stage's receipt names the context that ran it (nautilus-router, *Delegation*).
RECEIPTS = [
    "dockerize-repo/assets/install.md.template",
    "package-benchmark/references/receipts.md",  # the history.md header
    "serve-policy/assets/serving.md",
    "train-policy/assets/train.md.template",
    "cross-eval/assets/cross-eval-summary.md.template",
    "sft-campaign/references/identity-and-coverage.md",  # the campaign.md lines
]


@pytest.mark.parametrize("receipt", RECEIPTS)
def test_every_stage_receipt_names_the_context_that_ran_it(receipt):
    text = " ".join((PLUGIN_ROOT / "skills" / receipt).read_text().split())
    assert re.search(r"context\W[^.]{0,40}subagent\W+or\W+main", text, flags=re.IGNORECASE)

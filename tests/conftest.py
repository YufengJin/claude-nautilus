"""Shared pytest fixtures for nautilus train-pipeline tests.

Run from repo root:
    pytest tests/ -m "not e2e and not container"           # unit only
    pytest tests/ -m container                             # container integration
    pytest tests/ -m e2e                                   # full end-to-end
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
TESTS_DIR = Path(__file__).resolve().parent
FIXTURES_DIR = TESTS_DIR / "fixtures"

sys.path.insert(0, str(PLUGIN_ROOT / "scripts"))


def pytest_configure(config):
    config.addinivalue_line("markers", "container: requires docker daemon and pulled images")
    config.addinivalue_line("markers", "e2e: full /nautilus:train end-to-end with monitor subagent")


@pytest.fixture(scope="session")
def plugin_root() -> Path:
    return PLUGIN_ROOT


@pytest.fixture(scope="session")
def fixtures_dir() -> Path:
    return FIXTURES_DIR


@pytest.fixture(scope="session")
def dataset_schema_path(plugin_root) -> Path:
    return plugin_root / "mcp/nautilus/specs/datasets/_schema.json"


@pytest.fixture(scope="session")
def policy_schema_path(plugin_root) -> Path:
    return plugin_root / "mcp/nautilus/specs/policies/_schema.json"

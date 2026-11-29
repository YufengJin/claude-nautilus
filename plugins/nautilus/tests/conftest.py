"""Shared pytest fixtures for nautilus tests."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
TESTS_DIR = Path(__file__).resolve().parent
FIXTURES_DIR = TESTS_DIR / "fixtures"

sys.path.insert(0, str(PLUGIN_ROOT / "lib"))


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

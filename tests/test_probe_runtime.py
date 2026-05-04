"""Section J — probe_runtime unit tests (P1-1).

Tests the version probe + constraint parser + assert_torch_compatible.
Mocks subprocess for the docker exec call.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN_ROOT / "scripts" / "train-generator"))

import probe_runtime as pr  # noqa: E402


def _mock_versions(out: str):
    return subprocess.CompletedProcess(args=[], returncode=0, stdout=out + "\n", stderr="")


# J.1 parse a healthy probe output
def test_get_versions_parses():
    fake = _mock_versions('{"python": "3.11.5", "torch": "2.0.1+cu118", "torchvision": "0.15.2"}')
    with patch.object(subprocess, "run", return_value=fake):
        v = pr.get_versions("c")
    assert v["torch"] == "2.0.1+cu118"


# J.2 docker exec failure raises
def test_get_versions_failure():
    fake = subprocess.CompletedProcess(args=[], returncode=2,
                                       stdout="", stderr="container not running")
    with patch.object(subprocess, "run", return_value=fake):
        with pytest.raises(RuntimeError, match="rc=2"):
            pr.get_versions("c")


# J.3 constraint parser — valid
@pytest.mark.parametrize("op,actual,want,expect_ok", [
    (">=", "1.13.0", "1.13",  True),
    (">=", "1.12.1", "1.13",  False),
    ("<",  "1.12.0", "1.13",  True),
    ("<",  "1.13.0", "1.13",  False),
    ("==", "2.0.1",  "2.0.1", True),
    ("==", "2.0.0",  "2.0.1", False),
    (">",  "0.15.2", "0.15",  True),
    ("<=", "1.13.0", "1.13",  True),
])
def test_check_one_parametric(op, actual, want, expect_ok):
    err = pr._check_one("torch", actual, f"{op}{want}")
    if expect_ok:
        assert err is None
    else:
        assert err is not None and "torch" in err


# J.4 constraint parser — bad syntax
def test_check_one_bad_constraint():
    with pytest.raises(ValueError, match="bad constraint"):
        pr._check_one("torch", "1.0", "wrong-syntax")


# J.5 missing package surfaces in error
def test_check_one_missing():
    err = pr._check_one("torch", "<missing: ImportError>", ">=1.13")
    assert err is not None
    assert "not installed" in err


# J.6 strips +cuda suffix correctly
def test_parse_version_with_cuda_suffix():
    assert pr._parse_version("1.11.0+cu113") == (1, 11, 0)
    assert pr._parse_version("2.0.1+cu118") == (2, 0, 1)


# J.7 assert_torch_compatible passes when all constraints satisfied
def test_assert_torch_compatible_pass():
    fake = _mock_versions('{"python": "3.11.0", "torch": "2.0.1", "torchvision": "0.15.0"}')
    with patch.object(subprocess, "run", return_value=fake):
        pr.assert_torch_compatible("c", {
            "python": ">=3.9",
            "torch": ">=1.13",
            "torchvision": ">=0.14",
        })  # no raise


# J.8 fails on torch version
def test_assert_torch_compatible_torch_fail():
    fake = _mock_versions('{"python": "3.8.20", "torch": "1.11.0+cu113", "torchvision": "0.12.0+cu113"}')
    with patch.object(subprocess, "run", return_value=fake):
        with pytest.raises(pr.IncompatibleTorchError) as exc_info:
            pr.assert_torch_compatible("c", {"torch": ">=1.13"})
        msg = str(exc_info.value)
        assert "torch 1.11.0+cu113 fails constraint >=1.13" in msg
        assert "Observed versions:" in msg


# J.9 fails on multiple constraints — all surfaced together
def test_assert_torch_compatible_multi_fail():
    fake = _mock_versions('{"python": "3.8.20", "torch": "1.11.0+cu113", "torchvision": "0.12.0"}')
    with patch.object(subprocess, "run", return_value=fake):
        with pytest.raises(pr.IncompatibleTorchError) as exc_info:
            pr.assert_torch_compatible("c", {
                "python": ">=3.9",
                "torch": ">=1.13",
                "torchvision": ">=0.14",
            })
        msg = str(exc_info.value)
        # All three failures surface
        assert "python" in msg
        assert "torch" in msg
        assert "torchvision" in msg


# J.10 empty requires is a no-op (no probe call)
def test_assert_torch_compatible_empty_requires():
    with patch.object(subprocess, "run") as mock_run:
        pr.assert_torch_compatible("c", {})
        mock_run.assert_not_called()


# J.11 missing key in requires not in probe output → checked as missing
def test_assert_torch_compatible_unknown_pkg():
    fake = _mock_versions('{"python": "3.11.0", "torch": "2.0.1", "torchvision": "0.15.0"}')
    with patch.object(subprocess, "run", return_value=fake):
        with pytest.raises(pr.IncompatibleTorchError, match="not installed"):
            pr.assert_torch_compatible("c", {"jax": ">=0.4"})

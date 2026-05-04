"""Section K — probe_policy_class unit tests (P1-2)."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN_ROOT / "scripts" / "train-generator"))

import probe_policy_class as ppc  # noqa: E402


def _proc(rc: int, out: str = "", err: str = ""):
    return subprocess.CompletedProcess(args=[], returncode=rc, stdout=out, stderr=err)


# K.1 successful import returns silently
def test_assert_importable_success():
    fake = _proc(0, '{"ok": true, "name": "Policy"}\n')
    with patch.object(subprocess, "run", return_value=fake):
        ppc.assert_policy_class_importable("c", "pkg.mod.Policy")


# K.2 failed import raises with diagnosis
def test_assert_importable_module_not_found():
    payload = (
        '{"ok": false, "error_type": "ModuleNotFoundError", '
        '"error_msg": "No module named \'foo\'", '
        '"traceback_tail": "  File ...\\nModuleNotFoundError: No module named \'foo\'"}'
    )
    fake = _proc(2, payload + "\n")
    with patch.object(subprocess, "run", return_value=fake):
        with pytest.raises(ppc.PolicyClassImportError) as exc_info:
            ppc.assert_policy_class_importable("c", "foo.Bar")
        msg = str(exc_info.value)
        assert "ModuleNotFoundError" in msg
        assert "foo" in msg
        assert "Traceback tail" in msg


# K.3 attribute lookup failure surfaces in error
def test_assert_importable_attribute_error():
    payload = (
        '{"ok": false, "error_type": "AttributeError", '
        '"error_msg": "module has no attribute Policy", '
        '"traceback_tail": "AttributeError: ..."}'
    )
    fake = _proc(2, payload + "\n")
    with patch.object(subprocess, "run", return_value=fake):
        with pytest.raises(ppc.PolicyClassImportError, match="AttributeError"):
            ppc.assert_policy_class_importable("c", "pkg.NoSuchClass")


# K.4 docker exec returns non-zero with non-JSON stdout
def test_assert_importable_corrupt_output():
    fake = _proc(2, "Container not running\n", "docker daemon error")
    with patch.object(subprocess, "run", return_value=fake):
        with pytest.raises(ppc.PolicyClassImportError, match="probe failed to even start"):
            ppc.assert_policy_class_importable("c", "pkg.X")


# K.5 extra_sys_paths threaded through to docker exec command
def test_extra_sys_paths_passed_to_command():
    fake = _proc(0, '{"ok": true, "name": "Policy"}\n')
    with patch.object(subprocess, "run", return_value=fake) as mock_run:
        ppc.assert_policy_class_importable(
            "c", "pkg.mod.Policy",
            extra_sys_paths=["/workspace/dp", "/workspace/dp/src"],
        )
    cmd = mock_run.call_args[0][0]
    # Last two args are the extra paths
    assert cmd[-2] == "/workspace/dp"
    assert cmd[-1] == "/workspace/dp/src"


# K.6 unexpected ok=False payload still raises
def test_assert_importable_unexpected_payload():
    fake = _proc(0, '{"ok": false}\n')
    with patch.object(subprocess, "run", return_value=fake):
        with pytest.raises(ppc.PolicyClassImportError, match="unexpected probe result"):
            ppc.assert_policy_class_importable("c", "pkg.X")

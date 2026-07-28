"""Section F — run_smoke unit tests (no container; container e2e in test_e2e.py)."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN_ROOT / "lib" / "train-generator"))

import run_smoke as rs  # noqa: E402


# F.1 cmd assembly — pytorch
def test_assemble_smoke_cmd_pytorch():
    cmd = rs.assemble_smoke_cmd("pytorch", "scripts/train_libero.py",
                                max_steps=8, output_dir="/tmp/x")
    assert cmd == ["python3", "scripts/train_libero.py", "--max-steps", "8", "--output-dir", "/tmp/x"]


# F.2 cmd assembly — jax
def test_assemble_smoke_cmd_jax():
    cmd = rs.assemble_smoke_cmd("jax", "scripts/t.py", max_steps=4, output_dir="/o")
    assert "python3" in cmd
    assert "--max-steps" in cmd and "4" in cmd


# F.3 unknown framework rejected
def test_assemble_smoke_cmd_unknown_framework():
    with pytest.raises(ValueError):
        rs.assemble_smoke_cmd("tensorflow", "x.py", max_steps=1, output_dir="/o")


# F.4 loss parse — typical pytorch line
def test_parse_loss_line_pytorch():
    stdout = "step 0 loss=2.345 lr=0.001\nstep 1 loss=1.987"
    assert rs.parse_loss_lines(stdout) == [2.345, 1.987]


# F.5 loss parse — colon syntax
def test_parse_loss_line_colon():
    stdout = "epoch 1: loss: 0.456"
    assert rs.parse_loss_lines(stdout) == [0.456]


# F.6 loss parse — none
def test_parse_loss_line_none():
    assert rs.parse_loss_lines("") == []
    assert rs.parse_loss_lines("training started\nepoch 1 done") == []


# F.7 loss parse — scientific notation
def test_parse_loss_line_scientific():
    stdout = "loss=1.2e-3"
    assert rs.parse_loss_lines(stdout) == [0.0012]


# F.8 ckpt found
def test_assert_ckpt_saved_yes():
    fake = subprocess.CompletedProcess(args=[], returncode=0,
                                       stdout="/tmp/nautilus-smoke/model.pt\n", stderr="")
    with patch.object(subprocess, "run", return_value=fake):
        path = rs.assert_ckpt_saved("c", "/tmp/nautilus-smoke")
        assert path == "/tmp/nautilus-smoke/model.pt"


# F.9 ckpt missing
def test_assert_ckpt_saved_missing():
    fake = subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr="")
    with patch.object(subprocess, "run", return_value=fake):
        with pytest.raises(rs.SmokeFailure) as exc_info:
            rs.assert_ckpt_saved("c", "/tmp/nautilus-smoke")
        assert exc_info.value.stage == "ckpt_save"


# F.10 run_smoke — non-zero exit raises SmokeFailure
def test_run_smoke_nonzero_exit():
    fake = subprocess.CompletedProcess(args=[], returncode=1,
                                       stdout="", stderr="Traceback\n  RuntimeError: shape mismatch")
    with patch.object(subprocess, "run", return_value=fake):
        with pytest.raises(rs.SmokeFailure) as exc_info:
            rs.run_smoke(container="c", framework="pytorch",
                         entry_script_in_container="x.py")
        assert exc_info.value.stage == "forward"


#: `run_smoke` writes a freshness marker inside the container BEFORE the
#: trainer starts, so a checkpoint left by an earlier run cannot satisfy the
#: probe. That is one more `subprocess.run` than these mocks used to expect,
#: and it comes first.
MARKER_PROC = subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr="")


# F.11 run_smoke — clean run returns SmokeResult
def test_run_smoke_clean():
    smoke_proc = subprocess.CompletedProcess(
        args=[], returncode=0,
        stdout="step 0 loss=2.0\nstep 1 loss=1.5", stderr="",
    )
    find_proc = subprocess.CompletedProcess(
        args=[], returncode=0,
        stdout="/tmp/nautilus-smoke/ckpt.pt\n", stderr="",
    )
    # Three subprocess.run calls: the freshness marker, the smoke itself,
    # then the ckpt find.
    with patch.object(subprocess, "run",
                      side_effect=[MARKER_PROC, smoke_proc, find_proc]):
        result = rs.run_smoke(container="c", framework="pytorch",
                              entry_script_in_container="x.py")
    assert result.exit_code == 0
    assert result.losses == [2.0, 1.5]
    assert result.ckpt_path == "/tmp/nautilus-smoke/ckpt.pt"


# F.12 run_smoke — clean run but no loss line raises
def test_run_smoke_no_loss_raises():
    smoke_proc = subprocess.CompletedProcess(args=[], returncode=0,
                                             stdout="training done", stderr="")
    find_proc = subprocess.CompletedProcess(args=[], returncode=0,
                                            stdout="/tmp/nautilus-smoke/ckpt.pt\n", stderr="")
    with patch.object(subprocess, "run",
                      side_effect=[MARKER_PROC, smoke_proc, find_proc]):
        with pytest.raises(rs.SmokeFailure) as exc_info:
            rs.run_smoke(container="c", framework="pytorch",
                         entry_script_in_container="x.py")
        assert exc_info.value.stage == "loss_parse"


# F.14 Bug 4 — output_dir is shell-quoted in assert_ckpt_saved
def test_assert_ckpt_saved_quotes_output_dir():
    """Ensure paths with spaces or shell metacharacters are safely quoted."""
    fake = subprocess.CompletedProcess(args=[], returncode=0,
                                       stdout="/path with space/m.pt\n", stderr="")
    with patch.object(subprocess, "run", return_value=fake) as mock_run:
        rs.assert_ckpt_saved("c", "/tmp/path with space")
    sent_cmd = mock_run.call_args[0][0]
    sh_c = sent_cmd[-1]
    # Must contain the literal quoted form, not the unquoted one
    assert "'/tmp/path with space'" in sh_c
    # And no unquoted user input should appear
    assert "find /tmp/path with space" not in sh_c


def test_assert_ckpt_saved_blocks_injection():
    """Even an attacker-controlled output_dir cannot inject extra commands.

    shlex.quote wraps the dangerous string in single quotes so the shell treats
    it as a literal `find` argument; the rm portion never executes."""
    fake = subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr="")
    with patch.object(subprocess, "run", return_value=fake) as mock_run:
        try:
            rs.assert_ckpt_saved("c", "/tmp; rm -rf /")
        except rs.SmokeFailure:
            pass
    sh_c = mock_run.call_args[0][0][-1]
    # The injected string is fully wrapped in single quotes.
    assert "'/tmp; rm -rf /'" in sh_c
    # And the find still receives the quoted form (so unquoted `; rm` outside
    # the quotes is impossible).
    assert sh_c.startswith("find '/tmp; rm -rf /'")


# F.13 run_smoke — timeout
def test_run_smoke_timeout():
    # The marker call succeeds; the TRAINER is what times out.
    with patch.object(subprocess, "run",
                      side_effect=[MARKER_PROC,
                                   subprocess.TimeoutExpired(cmd="docker", timeout=1)]):
        with pytest.raises(rs.SmokeFailure) as exc_info:
            rs.run_smoke(container="c", framework="pytorch",
                         entry_script_in_container="x.py", timeout_s=1)
        assert exc_info.value.stage == "timeout"

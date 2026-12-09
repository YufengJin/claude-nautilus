"""Section F — run_smoke unit tests (no container)."""
from __future__ import annotations

import json
import shlex
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from cli_helpers import FakeBin, run_cli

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


# F.6b loss parse — the number has to be on the same line as `loss`
@pytest.mark.parametrize("text", ["building loss\n2026-11-30 start", "loss:\n8 workers", "loss\r 10%"])
def test_parse_loss_line_never_spans_lines(text):
    assert rs.parse_loss_lines(text) == []


# F.7 loss parse — scientific notation
def test_parse_loss_line_scientific():
    stdout = "loss=1.2e-3"
    assert rs.parse_loss_lines(stdout) == [0.0012]


# F.8 ckpt found
def test_assert_ckpt_saved_yes():
    fake = subprocess.CompletedProcess(args=[], returncode=0,
                                       stdout="/tmp/nautilus-smoke/model.pt\n", stderr="")
    with patch.object(subprocess, "run", return_value=fake):
        path = rs.assert_ckpt_saved("c", "/tmp/nautilus-smoke", marker="/m")
        assert path == "/tmp/nautilus-smoke/model.pt"


# F.9 ckpt missing
def test_assert_ckpt_saved_missing():
    fake = subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr="")
    with patch.object(subprocess, "run", return_value=fake):
        with pytest.raises(rs.SmokeFailure) as exc_info:
            rs.assert_ckpt_saved("c", "/tmp/nautilus-smoke", marker="/m")
        assert exc_info.value.stage == "ckpt_save"


# F.10-F.13 the whole CLI: a real trainer process behind a fake `docker exec`
SAVES = "pathlib.Path(sys.argv[-1], 'model.pt').write_bytes(b'x')"
PRINTS = "print('step=0 loss=2.0'); print('step=1 loss=1.5'); print('a warning', file=sys.stderr)"


@pytest.mark.parametrize(("body", "stage", "stdout", "stderr"), [
    pytest.param(f"{PRINTS}; {SAVES}", None,
                 "step=0 loss=2.0\nstep=1 loss=1.5\n", "a warning\n", id="pass"),
    pytest.param(f"{PRINTS}; raise RuntimeError('shape mismatch')", "forward",
                 "loss=1.5\n", "RuntimeError: shape mismatch\n", id="forward"),
    pytest.param(f"{PRINTS}; sys.exit(3)", "exit", "loss=1.5\n", "a warning\n", id="exit"),
    pytest.param(PRINTS, "ckpt_save", "loss=1.5\n", "a warning\n", id="ckpt_save"),
    pytest.param(f"print('done'); {SAVES}", "loss_parse", "done\n", "", id="loss_parse"),
    pytest.param("print('step=0 loss=2.0', flush=True); import time; time.sleep(30)", "timeout",
                 "step=0 loss=2.0\n", "", id="timeout"),
    pytest.param(f"{PRINTS}; sys.stdout.flush(); sys.stdout.buffer.write(bytes([255])); {SAVES}",
                 None, "loss=1.5\n\ufffd", "a warning\n", id="not-utf8"),
    pytest.param(f"print('loss=2.0\\nloss=1.5', file=sys.stderr); {SAVES}", None,
                 "", "loss=2.0\nloss=1.5\n", id="loss-on-stderr"),
])
def test_the_run_keeps_what_the_trainer_printed(tmp_path, body, stage, stdout, stderr):
    fake = FakeBin(tmp_path)
    fake.add("docker", 'shift 2; exec "$@"')
    script = tmp_path / "train.py"
    script.write_text(f"import pathlib, sys\n{body}\n")
    logs = tmp_path / "new" / "logs"
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "earlier.pt").write_bytes(b"x")  # an earlier run's: never this run's evidence
    proc = run_cli("lib/train-generator/run_smoke.py", "--container", "c",
                   "--framework", "pytorch", "--entry-script", script,
                   "--output-dir", tmp_path / "out", "--log-dir", logs,
                   "--timeout-s", 2 if stage == "timeout" else 30, env=fake.env())
    verdict = json.loads(proc.stdout)
    assert (proc.returncode, verdict["ok"]) == ((2, False) if stage else (0, True)), proc.stderr
    assert verdict.get("stage") == stage
    if not stage:
        assert (verdict["loss_count"], verdict["first_loss"]) == (2, 2.0)
        assert verdict["ckpt_path"] == str(tmp_path / "out" / "model.pt")
    assert Path(verdict["log_dir"]) == logs
    assert (logs / "stdout.log").read_text(errors="replace").endswith(stdout)
    assert (logs / "stderr.log").read_text().endswith(stderr)


# F.14 output_dir is shell-quoted in assert_ckpt_saved
def test_assert_ckpt_saved_quotes_output_dir():
    """Ensure paths with spaces or shell metacharacters are safely quoted."""
    fake = subprocess.CompletedProcess(args=[], returncode=0,
                                       stdout="/path with space/m.pt\n", stderr="")
    with patch.object(subprocess, "run", return_value=fake) as mock_run:
        rs.assert_ckpt_saved("c", "/tmp/path with space", marker="/m")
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
            rs.assert_ckpt_saved("c", "/tmp; rm -rf /", marker="/m")
        except rs.SmokeFailure:
            pass
    sh_c = mock_run.call_args[0][0][-1]
    # The injected string is fully wrapped in single quotes.
    assert "'/tmp; rm -rf /'" in sh_c
    # And the find still receives the quoted form (so unquoted `; rm` outside
    # the quotes is impossible).
    assert sh_c.startswith("find '/tmp; rm -rf /'")


_REAL_RUN = subprocess.run


def _run_locally(argv, **kw):
    """Run the `docker exec <c> sh -c <script>` the checker builds, minus docker."""
    assert argv[:2] == ["docker", "exec"]
    return _REAL_RUN(argv[3:], **kw)


def _stamp(out):
    out.mkdir(parents=True, exist_ok=True)
    marker = out / ".nautilus-smoke-start"
    marker.write_text("")
    import os
    os.utime(marker, (1, 1))  # anything written afterwards is newer
    return str(marker)


# F.15 real `find` over real layouts: torch, FSDP2, and an Orbax step dir
@pytest.mark.parametrize("relpath", [
    "model.pt",
    "ckpt/step_8/__0_0.distcp",
    # openpi / Orbax: <base>/<config>/<exp>/<step>/params/_METADATA (depth 5, no extension)
    "pi0/exp/8/params/_METADATA",
    "pi0/exp/8/_CHECKPOINT_METADATA",
])
def test_assert_ckpt_saved_finds_real_layout(tmp_path, relpath):
    out = tmp_path / "smoke"
    marker = _stamp(out)
    f = out / relpath
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_bytes(b"x")
    with patch.object(subprocess, "run", side_effect=_run_locally):
        assert rs.assert_ckpt_saved("c", str(out), marker=marker) == str(f)


# F.16 an Orbax tree with no recognised file still fails ckpt_save
def test_assert_ckpt_saved_ignores_unrelated_files(tmp_path):
    out = tmp_path / "smoke"
    marker = _stamp(out)
    (out / "pi0" / "exp").mkdir(parents=True)
    (out / "pi0" / "exp" / "wandb_id.txt").write_text("x")
    with patch.object(subprocess, "run", side_effect=_run_locally):
        with pytest.raises(rs.SmokeFailure) as exc_info:
            rs.assert_ckpt_saved("c", str(out), marker=marker)
    assert exc_info.value.stage == "ckpt_save"


# F.17 a trainer configured on its command line keeps its own options, loop and checkpoint format
CLI_TRAINER = """\
import argparse, pathlib
p = argparse.ArgumentParser()
p.add_argument("--policy.type", required=True)
p.add_argument("--steps", type=int, required=True)
p.add_argument("--output_dir", required=True)
a = p.parse_args()
out = pathlib.Path(a.output_dir)
out.mkdir(parents=True)  # refuses a directory that already exists
for step in range(a.steps):
    print(f"step:{step} loss:{1 / (step + 1):.3f}")
ckpt = out / "checkpoints" / f"{a.steps:06d}" / "pretrained_model" / "model.safetensors"
ckpt.parent.mkdir(parents=True)
ckpt.write_bytes(b"x")
"""


def _smoke(tmp_path, *args):
    fake = FakeBin(tmp_path)
    fake.add("docker", 'shift 2; exec "$@"')
    trainer = tmp_path / "trainer.py"
    trainer.write_text(CLI_TRAINER)
    proc = run_cli("lib/train-generator/run_smoke.py", "--container", "c", "--framework", "pytorch",
                   "--entry-script", trainer, "--output-dir", tmp_path / "out",
                   "--log-dir", tmp_path / "logs", "--step-flag=--steps",
                   "--output-flag=--output_dir", *args, "--", "--policy.type=act", env=fake.env())
    return trainer, json.loads(proc.stdout), proc


def test_a_trainer_with_required_arguments_runs_on_its_own_step_and_output_options(tmp_path):
    trainer, verdict, proc = _smoke(tmp_path)
    assert (proc.returncode, verdict["ok"], verdict["loss_count"]) == (0, True, 8), proc.stderr
    assert verdict["ckpt_path"] == str(
        tmp_path / "out/checkpoints/000008/pretrained_model/model.safetensors")
    assert verdict["command"] == (f"python3 {trainer} --policy.type=act --steps 8 "
                                  f"--output_dir {tmp_path / 'out'}")
    assert not (tmp_path / "out.nautilus-smoke-start").exists(), "the run's reference file is removed"


# F.18 a probe records the run; the command a longer run reuses is the trainer's own
PROBE = """\
import pathlib, runpy, sys
pathlib.Path(sys.argv[0]).with_suffix(".argv").write_text("\\n".join(sys.argv[1:]))
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name="__main__")
"""


def test_the_printed_command_is_the_trainers_even_when_a_probe_ran_it(tmp_path):
    probe = tmp_path / "probe.py"
    probe.write_text(PROBE)
    trainer, verdict, proc = _smoke(tmp_path, "--probe", probe)
    assert (proc.returncode, verdict["ok"]) == (0, True), proc.stderr
    assert probe.with_suffix(".argv").read_text().split("\n") == verdict["command"].split()[1:]
    assert verdict["command"].startswith(f"python3 {trainer} ") and "probe" not in verdict["command"]


# F.19 a trainer configured by `key=value` overrides (Hydra) takes both values in the same word
KEY_VALUE_TRAINER = """\
import pathlib, sys
cfg = dict(arg.split("=", 1) for arg in sys.argv[1:])  # a word without `=` fails here
for step in range(int(cfg["training.max_steps"])):
    print(f"loss: {1 / (step + 1):.3f}")
out = pathlib.Path(cfg["hydra.run.dir"])
out.mkdir(parents=True, exist_ok=True)
(out / "ckpt.pt").write_bytes(b"x")
"""


def test_a_key_value_trainer_runs_on_its_own_overrides_and_its_command_reruns(tmp_path):
    fake = FakeBin(tmp_path)
    fake.add("docker", 'shift 2; exec "$@"')
    trainer = tmp_path / "train.py"
    trainer.write_text(KEY_VALUE_TRAINER)
    proc = run_cli("lib/train-generator/run_smoke.py", "--container", "c", "--framework", "pytorch",
                   "--entry-script", trainer, "--output-dir", tmp_path / "out",
                   "--log-dir", tmp_path / "logs", "--step-flag=training.max_steps=",
                   "--output-flag=hydra.run.dir=", env=fake.env())
    verdict = json.loads(proc.stdout)
    assert (proc.returncode, verdict["ok"], verdict["loss_count"]) == (0, True, 8), proc.stderr
    assert verdict["command"] == (f"python3 {trainer} training.max_steps=8 "
                                  f"hydra.run.dir={tmp_path / 'out'}")
    rerun = subprocess.run(shlex.split(verdict["command"].replace("python3", sys.executable, 1)),
                           capture_output=True, text=True)
    assert rerun.returncode == 0 and rerun.stdout.count("loss:") == 8, rerun.stderr

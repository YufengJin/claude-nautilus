#!/usr/bin/env python3
"""Run a training script for ~8 steps inside the policy container,
verify a checkpoint is saved and the loss line was emitted at least once.

The trainer is called with its own step-limit and output-directory options
(`--step-flag`, `--output-flag`; one ending in `=`, such as a Hydra override
`training.max_steps=`, takes its value in the same word) and any arguments
after `--`. A `--probe`
runs in front of it as `python3 <probe> <entry script> <args>`; the printed
`command` is the trainer's alone, so a longer run reuses it as is.
"""
from __future__ import annotations

import re
import shlex
import subprocess
from dataclasses import dataclass, field
from pathlib import Path


_LOSS_LINE_RE = re.compile(r"\bloss[ \t=:]+([+-]?\d+\.?\d*(?:[eE][+-]?\d+)?)\b", re.IGNORECASE)


# What counts as a checkpoint file. Orbax (JAX) writes extension-less files
# (`_CHECKPOINT_METADATA` at commit, `_METADATA` per item) under
# <run>/<step>/<item>/, so it needs both the names and the depth.
CKPT_PATTERNS = ("*.pt", "*.ckpt", "*.safetensors", "*.npz", "*.bin", "*.distcp",
                 "*.msgpack", "_CHECKPOINT_METADATA", "_METADATA")
CKPT_NAME_EXPR = " -o ".join(f'-name "{p}"' for p in CKPT_PATTERNS)
CKPT_MAX_DEPTH = 6


class SmokeFailure(Exception):
    def __init__(self, stage: str, detail: str = ""):
        super().__init__(f"[{stage}] {detail}")
        self.stage = stage
        self.detail = detail


@dataclass
class SmokeResult:
    exit_code: int
    losses: list[float] = field(default_factory=list)
    ckpt_path: str = ""
    duration_s: float = 0.0


def assemble_smoke_cmd(
    framework: str,
    entry_script_in_container: str,
    *,
    max_steps: int = 8,
    output_dir: str = "/tmp/nautilus-smoke",
    step_flag: str = "--max-steps",
    output_flag: str = "--output-dir",
    trainer_args: tuple[str, ...] | list[str] = (),
) -> list[str]:
    """Build the trainer's python command (without docker exec wrapper or probe)."""
    if framework not in {"pytorch", "jax"}:
        raise ValueError(f"unknown framework: {framework!r}")
    def option(flag: str, value: str) -> list[str]:
        return [flag + value] if flag.endswith("=") else [flag, value]

    return ["python3", entry_script_in_container, *trainer_args,
            *option(step_flag, str(max_steps)), *option(output_flag, output_dir)]


def parse_loss_lines(stdout: str) -> list[float]:
    """Extract numeric loss values from any line containing 'loss=...' / 'loss: ...'."""
    return [float(m.group(1)) for m in _LOSS_LINE_RE.finditer(stdout)]


def stamp_marker(container: str, output_dir: str) -> str:
    """Create the freshness reference inside `container`; return its path.

    Called before the trainer starts. Its mtime is what `assert_ckpt_saved`
    compares against, so both sides of the comparison are container-side
    files and no clock has to be reconciled. It sits beside the output
    directory, which is left for the trainer to create, and is removed
    after the check.
    """
    marker = f"{output_dir.rstrip('/')}.nautilus-smoke-start"
    subprocess.run(
        ["docker", "exec", container, "sh", "-c",
         f"mkdir -p {shlex.quote(str(Path(marker).parent))} && : > {shlex.quote(marker)}"],
        capture_output=True, text=True, check=False,
    )
    return marker


def assert_ckpt_saved(container: str, output_dir: str, *, marker: str) -> str:
    """Verify THIS RUN wrote a checkpoint under output_dir; return its path.

    Only files newer than `marker` (a container-side file stamped before the
    trainer started) count, so a checkpoint left by an earlier run cannot
    certify a trainer that crashed before saving. `-newer <file>` is POSIX;
    `-newermt` is GNU-only and BusyBox rejects it (silently, given the
    `2>/dev/null`). Both paths are shell-quoted."""
    quoted = shlex.quote(output_dir)
    res = subprocess.run(
        ["docker", "exec", container, "sh", "-c",
         f'find {quoted} -maxdepth {CKPT_MAX_DEPTH} -type f '
         f'\\( {CKPT_NAME_EXPR} \\) -newer {shlex.quote(marker)} '
         '2>/dev/null | head -1'],
        capture_output=True, text=True, check=False,
    )
    found = (res.stdout or "").strip()
    if not found:
        raise SmokeFailure(
            stage="ckpt_save",
            detail=f"no checkpoint file written by this run under {output_dir} "
                   "(an older checkpoint left by a previous run does not count)",
        )
    return found


def run_smoke(
    *,
    container: str,
    framework: str,
    entry_script_in_container: str,
    log_dir: Path,
    max_steps: int = 8,
    output_dir: str = "/tmp/nautilus-smoke",
    step_flag: str = "--max-steps",
    output_flag: str = "--output-dir",
    trainer_args: tuple[str, ...] | list[str] = (),
    probe: str | None = None,
    extra_env: dict[str, str] | None = None,
    timeout_s: int = 1800,
) -> SmokeResult:
    """Full smoke: docker exec the entry script, verify ckpt + loss.

    All the trainer prints goes to `stdout.log` and `stderr.log` in `log_dir`,
    on the host, whatever the outcome."""
    cmd = ["docker", "exec"]
    for k, v in (extra_env or {}).items():
        cmd += ["-e", f"{k}={v}"]
    trainer = assemble_smoke_cmd(
        framework, entry_script_in_container,
        max_steps=max_steps, output_dir=output_dir,
        step_flag=step_flag, output_flag=output_flag, trainer_args=trainer_args,
    )
    cmd += [container] + (["python3", probe, *trainer[1:]] if probe else trainer)
    import time
    t0 = time.time()
    # Before the trainer runs: the reference a checkpoint has to beat.
    marker = stamp_marker(container, output_dir)
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        logs = log_dir / "stdout.log", log_dir / "stderr.log"
        with logs[0].open("wb") as out, logs[1].open("wb") as err:
            try:
                proc = subprocess.run(cmd, stdout=out, stderr=err, timeout=timeout_s)
            except subprocess.TimeoutExpired as e:
                raise SmokeFailure(stage="timeout", detail=str(e))
        duration = time.time() - t0

        stdout, stderr = (log.read_text(errors="replace") for log in logs)
        losses = parse_loss_lines(stdout) + parse_loss_lines(stderr)

        if proc.returncode != 0:
            raise SmokeFailure(
                stage="forward" if "Traceback" in stderr else "exit",
                detail=(stderr or stdout)[-2000:],
            )

        ckpt = assert_ckpt_saved(container, output_dir, marker=marker)

        if not losses:
            raise SmokeFailure(
                stage="loss_parse",
                detail="trainer produced no recognizable loss line",
            )

        return SmokeResult(
            exit_code=proc.returncode,
            losses=losses, ckpt_path=ckpt, duration_s=duration,
        )
    finally:
        subprocess.run(["docker", "exec", container, "rm", "-f", marker],
                       capture_output=True, check=False)


def main():
    import argparse, json, sys
    p = argparse.ArgumentParser()
    p.add_argument("--container", required=True)
    p.add_argument("--framework", required=True, choices=["pytorch", "jax"])
    p.add_argument("--entry-script", required=True)
    p.add_argument("--max-steps", type=int, default=8)
    p.add_argument("--output-dir", default="/tmp/nautilus-smoke")
    p.add_argument("--step-flag", default="--max-steps",
                   help="the trainer's own step-limit option; pass as --step-flag=<option>")
    p.add_argument("--output-flag", default="--output-dir",
                   help="the trainer's own output-directory option; pass as --output-flag=<option>")
    p.add_argument("--probe", default=None,
                   help="a recorder run as `python3 <probe> <entry script> <args>`; "
                        "the printed command leaves it out")
    p.add_argument("trainer_args", nargs="*",
                   help="after `--`: arguments the trainer is always run with")
    p.add_argument("--log-dir", required=True, type=Path,
                   help="host directory for the trainer's stdout.log and stderr.log; "
                        "a re-run replaces both")
    p.add_argument("--timeout-s", type=int, default=1800)
    args = p.parse_args()
    log_dir = args.log_dir.resolve()
    command = shlex.join(assemble_smoke_cmd(
        args.framework, args.entry_script, max_steps=args.max_steps,
        output_dir=args.output_dir, step_flag=args.step_flag,
        output_flag=args.output_flag, trainer_args=args.trainer_args))
    try:
        result = run_smoke(
            container=args.container,
            framework=args.framework,
            entry_script_in_container=args.entry_script,
            log_dir=log_dir,
            max_steps=args.max_steps,
            output_dir=args.output_dir,
            step_flag=args.step_flag,
            output_flag=args.output_flag,
            trainer_args=args.trainer_args,
            probe=args.probe,
            timeout_s=args.timeout_s,
        )
    except SmokeFailure as e:
        print(json.dumps({"ok": False, "stage": e.stage, "detail": e.detail,
                          "command": command, "log_dir": str(log_dir)}))
        sys.exit(2)
    print(json.dumps({
        "ok": True,
        "exit_code": result.exit_code,
        "loss_count": len(result.losses),
        "first_loss": result.losses[0] if result.losses else None,
        "ckpt_path": result.ckpt_path,
        "duration_s": round(result.duration_s, 2),
        "command": command,
        "log_dir": str(log_dir),
    }))


if __name__ == "__main__":
    main()

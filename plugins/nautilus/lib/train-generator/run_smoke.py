#!/usr/bin/env python3
"""Run the rendered training script for ~8 steps inside the policy container,
verify a checkpoint is saved and the loss line was emitted at least once.
"""
from __future__ import annotations

import re
import shlex
import subprocess
from dataclasses import dataclass, field
from pathlib import Path


_LOSS_LINE_RE = re.compile(r"\bloss[\s=:]+([+-]?\d+\.?\d*(?:[eE][+-]?\d+)?)\b", re.IGNORECASE)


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
    stdout: str
    stderr: str
    losses: list[float] = field(default_factory=list)
    ckpt_path: str = ""
    duration_s: float = 0.0


def assemble_smoke_cmd(
    framework: str,
    entry_script_in_container: str,
    *,
    max_steps: int = 8,
    output_dir: str = "/tmp/nautilus-smoke",
) -> list[str]:
    """Build the python command (without docker exec wrapper)."""
    if framework not in {"pytorch", "jax"}:
        raise ValueError(f"unknown framework: {framework!r}")
    return [
        "python3", entry_script_in_container,
        "--max-steps", str(max_steps),
        "--output-dir", output_dir,
    ]


def parse_loss_lines(stdout: str) -> list[float]:
    """Extract numeric loss values from any line containing 'loss=...' / 'loss: ...'."""
    return [float(m.group(1)) for m in _LOSS_LINE_RE.finditer(stdout)]


def stamp_marker(container: str, output_dir: str) -> str:
    """Create the freshness reference inside `container`; return its path.

    Called before the trainer starts. Its mtime is what `assert_ckpt_saved`
    compares against, so both sides of the comparison are container-side
    files and no clock has to be reconciled.
    """
    marker = f"{output_dir.rstrip('/')}/.nautilus-smoke-start"
    subprocess.run(
        ["docker", "exec", container, "sh", "-c",
         f"mkdir -p {shlex.quote(output_dir)} && : > {shlex.quote(marker)}"],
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
    max_steps: int = 8,
    output_dir: str = "/tmp/nautilus-smoke",
    extra_env: dict[str, str] | None = None,
    timeout_s: int = 1800,
) -> SmokeResult:
    """Full smoke: docker exec the entry script, verify ckpt + loss."""
    cmd = ["docker", "exec"]
    for k, v in (extra_env or {}).items():
        cmd += ["-e", f"{k}={v}"]
    cmd += [container] + assemble_smoke_cmd(
        framework, entry_script_in_container,
        max_steps=max_steps, output_dir=output_dir,
    )
    import time
    t0 = time.time()
    # Before the trainer runs: the reference a checkpoint has to beat.
    marker = stamp_marker(container, output_dir)
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s)
    except subprocess.TimeoutExpired as e:
        raise SmokeFailure(stage="timeout", detail=str(e))
    duration = time.time() - t0

    losses = parse_loss_lines(proc.stdout) + parse_loss_lines(proc.stderr)

    if proc.returncode != 0:
        raise SmokeFailure(
            stage="forward" if "Traceback" in proc.stderr else "exit",
            detail=(proc.stderr or proc.stdout)[-2000:],
        )

    ckpt = assert_ckpt_saved(container, output_dir, marker=marker)

    if not losses:
        raise SmokeFailure(
            stage="loss_parse",
            detail="trainer produced no recognizable loss line",
        )

    return SmokeResult(
        exit_code=proc.returncode,
        stdout=proc.stdout, stderr=proc.stderr,
        losses=losses, ckpt_path=ckpt, duration_s=duration,
    )


def main():
    import argparse, json, sys
    p = argparse.ArgumentParser()
    p.add_argument("--container", required=True)
    p.add_argument("--framework", required=True, choices=["pytorch", "jax"])
    p.add_argument("--entry-script", required=True)
    p.add_argument("--max-steps", type=int, default=8)
    p.add_argument("--output-dir", default="/tmp/nautilus-smoke")
    p.add_argument("--timeout-s", type=int, default=1800)
    args = p.parse_args()
    try:
        result = run_smoke(
            container=args.container,
            framework=args.framework,
            entry_script_in_container=args.entry_script,
            max_steps=args.max_steps,
            output_dir=args.output_dir,
            timeout_s=args.timeout_s,
        )
    except SmokeFailure as e:
        print(json.dumps({"ok": False, "stage": e.stage, "detail": e.detail}))
        sys.exit(2)
    print(json.dumps({
        "ok": True,
        "exit_code": result.exit_code,
        "loss_count": len(result.losses),
        "first_loss": result.losses[0] if result.losses else None,
        "ckpt_path": result.ckpt_path,
        "duration_s": round(result.duration_s, 2),
    }))


if __name__ == "__main__":
    main()

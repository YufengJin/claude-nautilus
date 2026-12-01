"""Run a plugin CLI the way an agent does, with fake binaries ahead of PATH."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parents[1]


class FakeBin:
    """A directory of fake executables that record every call they receive."""

    def __init__(self, root: Path) -> None:
        self.dir = root / "fake-bin"
        self.dir.mkdir()
        self.log = root / "fake-bin.log"

    def add(self, name: str, body: str) -> None:
        path = self.dir / name
        path.write_text(f"#!/bin/sh\nprintf '%s\\n' \"{name} $*\" >> '{self.log}'\n{body}\n")
        path.chmod(0o755)

    def calls(self) -> list[str]:
        return self.log.read_text().splitlines() if self.log.exists() else []

    def env(self, *, only: bool = False, **extra: str) -> dict[str, str]:
        """The caller's environment minus git state; `only` hides the real PATH."""
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env["PATH"] = str(self.dir) if only else f"{self.dir}{os.pathsep}{env['PATH']}"
        env["GIT_CONFIG_GLOBAL"] = os.devnull
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env.update(extra)
        return env


def run_cli(script: str, *args, env: dict[str, str] | None = None,
            cwd: Path | None = None) -> subprocess.CompletedProcess:
    """`script` is relative to the plugin root."""
    return subprocess.run(
        [sys.executable, str(PLUGIN_ROOT / script), *map(str, args)],
        capture_output=True, text=True, env=env, cwd=cwd, timeout=60,
    )

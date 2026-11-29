#!/usr/bin/env python3
"""One routing probe: run a deictic prompt under a plugin and classify what fired.

Usage: probe.py <case>:<expected-skill> <case-dir> <plugin-dir|NONE> "<prompt>"

Verdicts, in the order they are checked:

  ROUTED       the expected skill was invoked. The only pass.
  MISROUTED    some worker skill fired, but not the expected one.
  TIMEOUT      the wall clock ran out, usually because the agent routed
               correctly and began real work (a docker build) the fixture
               cannot support.
  TRUNCATED    the turn budget ran out before any worker skill fired. Not
               evidence either way -- rerun it rather than scoring it.
  ROUTER-ONLY  nautilus-router opened and nothing else did, with turns left:
               the model learned the skill names, then asked the user for
               paths that were sitting in the working directory.
  NO-SKILL     no skill at all. Expected for the NONE control; a failure when
               a plugin is loaded.

ROUTER-ONLY and TRUNCATED look identical in a transcript tail and mean opposite
things, which is why this is a script and not a grep.
"""
from __future__ import annotations

import json
import subprocess
import sys
import time

MODEL = "claude-haiku-4-5-20251001"
# The model spends two or three turns reading the fixture before it routes,
# which is the behaviour being rewarded; much above six, a correctly-routed run
# gets far enough into a real container build to hit the wall clock instead.
MAX_TURNS = 6
WALL_SECONDS = 300
ROUTER = "nautilus:nautilus-router"


def main() -> int:
    label, case, plugin, prompt = sys.argv[1:5]
    expected = label.split(":", 1)[1] if ":" in label else ""

    cmd = [
        "claude", "-p", prompt,
        "--model", MODEL,
        "--output-format", "stream-json", "--verbose",
        "--permission-mode", "bypassPermissions",
        "--max-turns", str(MAX_TURNS),
    ]
    if plugin != "NONE":
        cmd += ["--plugin-dir", plugin]

    t0 = time.time()
    try:
        proc = subprocess.run(
            cmd, cwd=case, capture_output=True, text=True, timeout=WALL_SECONDS
        )
        stdout, stderr = proc.stdout, proc.stderr
        timed_out = False
    except subprocess.TimeoutExpired as exc:
        raw = exc.stdout or b""
        stdout = raw.decode(errors="replace") if isinstance(raw, bytes) else raw
        stderr = ""
        timed_out = True
    elapsed = time.time() - t0

    skills: list[str] = []
    tools: list[str] = []
    final = ""
    stop_reason = ""
    for line in stdout.splitlines():
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if ev.get("subtype") in {"error_max_turns", "success"}:
            stop_reason = ev["subtype"]
        msg = ev.get("message") or {}
        for block in msg.get("content", []) or []:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "tool_use":
                tools.append(block["name"])
                if block["name"] == "Skill":
                    skills.append(str(block.get("input", {}).get("skill", "?")))
            elif block.get("type") == "text" and msg.get("role") == "assistant":
                final = block["text"]

    workers = [s for s in skills if s != ROUTER and s.startswith("nautilus:")]
    if expected and f"nautilus:{expected}" in skills:
        verdict = "ROUTED"
    elif workers:
        verdict = "MISROUTED"
    elif timed_out:
        verdict = "TIMEOUT"
    # Budget exhaustion is checked BEFORE ROUTER-ONLY: a run still exploring
    # when the turns ran out has not demonstrated the defect.
    elif stop_reason == "error_max_turns":
        verdict = "TRUNCATED"
    elif skills:
        verdict = "ROUTER-ONLY"
    else:
        verdict = "NO-SKILL"

    print(f"{verdict:12} [{label}] {elapsed:5.1f}s  tools={', '.join(tools) or 'none'}")
    for s in skills:
        print(f"             skill -> {s}")
    print(f"             final: {final[:220]!r}")
    if stderr.strip():
        print(f"             stderr: {stderr[:300]}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

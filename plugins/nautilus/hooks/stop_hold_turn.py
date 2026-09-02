#!/usr/bin/env python3
"""Stop / SubagentStop: refuse to end the turn while a registered wait is open.

Why this exists. Four sft-campaign sessions, three versions of the SKILL.md
paragraph telling them not to, ended their turn "while training runs" -- twice
handing the wait to a background task, twice just stopping with a status
report. Every one of them had the paragraph in context. The convergence check,
the evaluation and the score never happened; someone else had to serve the
checkpoint hours later. A rule that fails four times out of four in prose is
not a prose rule, so this hook makes the turn hold mechanically.

The contract. When a session starts work it has to wait for -- a training run,
a queued job, an evaluation -- it writes `<cwd>/.nautilus/hold-turn`, one line
per open wait saying what is awaited and how to tell it is done. The PreToolUse
bash guard writes that file too, when it sees a command that starts or waits on
such work. While the file exists, this hook blocks the stop and hands the model
the file's contents plus the way forward: wait in the foreground, re-issue when
the host caps command duration, and delete the file only when the awaited result
exists or input only the user can give is missing. Deleting the file is the
deliberate act that ends the turn.

A block is not a wall. It is bounded (BLOCK_CAP consecutive blocks, then the
stop is allowed with a warning) so a model that cannot act on the message does
not loop forever, and the message always names the file so an override is one
command away.

Hooks exist on Claude Code and OpenCode only. Nothing may depend on this one;
the prose rule stays in the skill for hosts without it.

Exit status is always 0. The block is expressed as `decision: "block"` on
stdout, the documented shape for Stop hooks; exit 2 would also block but throws
stdout away.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

PREFIX = "nautilus hold-turn hook: "
HOLD_FILE = Path(".nautilus") / "hold-turn"
BLOCK_CAP = 72  # 72 x a 10-minute foreground wait = 12 hours before the cap lifts


def emit(obj: dict) -> None:
    json.dump(obj, sys.stdout)
    sys.stdout.write("\n")


def main() -> int:
    raw = sys.stdin.read()
    try:
        payload = json.loads(raw)
    except (json.JSONDecodeError, ValueError) as exc:
        emit({"systemMessage": PREFIX + f"payload was not valid JSON ({exc}); the stop "
                                        "was not checked."})
        return 0
    if not isinstance(payload, dict):
        emit({"systemMessage": PREFIX + "payload was not an object; the stop was not checked."})
        return 0

    cwd = payload.get("cwd") or os.getcwd()
    hold = Path(cwd) / HOLD_FILE
    if not hold.is_file():
        return 0

    try:
        lines = [ln for ln in hold.read_text(encoding="utf-8").splitlines() if ln.strip()]
    except OSError as exc:
        emit({"systemMessage": PREFIX + f"{hold} exists but could not be read "
                                        f"({type(exc).__name__}); the stop was allowed."})
        return 0

    counter = hold.with_name(hold.name + ".blocks")
    try:
        blocks = int(counter.read_text().strip() or 0) if counter.is_file() else 0
    except (OSError, ValueError):
        blocks = 0
    blocks += 1
    try:
        counter.write_text(f"{blocks}\n")
    except OSError:
        pass

    waits = "\n".join(f"  - {ln}" for ln in lines) or "  - (file is empty)"
    if blocks > BLOCK_CAP:
        emit({"systemMessage": PREFIX + f"{hold} still lists open waits after {BLOCK_CAP} "
                                        "blocked stops; the cap lifted and this stop was "
                                        "allowed. The awaited work has NOT been reported."})
        return 0

    reason = (
        f"{PREFIX}`{hold}` lists work this session registered as awaited and has not yet "
        f"resolved (block {blocks} of {BLOCK_CAP}):\n{waits}\n\n"
        "This is the sft-campaign skill's step-4 mechanism (a campaign does not end its turn "
        "while a job it started is still producing the result it exists for). To proceed:\n"
        "  1. wait in the FOREGROUND: one blocking command (a poll loop, `docker wait`, "
        "`flock`) with the longest timeout the host allows, re-issued while the condition is "
        "unmet; never `run_in_background`;\n"
        "  2. when a line's result exists (checkpoint, score file), act on it and remove the "
        "line; when input only the user can give is missing, say exactly what is missing;\n"
        f"  3. delete `{hold}` when every line is resolved -- that deletion ends the turn. "
        "If the file is stale (the work is done or was never started), deleting it is the "
        "correct action."
    )
    emit({"decision": "block", "reason": reason})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""PostToolUse on Bash: apply the hold requests `hold.py` printed.

A hold is registered only when the model runs `hold.py add` and that command
actually ran -- PostToolUse does not fire for a command that was refused or never
executed. This hook reads the `nautilus-hold-op:` lines from the command's output,
and only when the command itself invoked `hold.py`, so a `grep` or `cat` that merely
shows such a line registers nothing. The identity comes from the payload:
`session_id`, plus `agent_id` when the call came from a subagent.

The previous design registered holds from command keywords (`nohup`, `flock`,
`sbatch`, ...) and `run_in_background`, into `<cwd>/.nautilus/hold-turn`, shared by
every session in that directory. It held unrelated sessions and fired on read-only
commands that merely mentioned the words; see `hold_state.py`.

Exit status is always 0.
"""

from __future__ import annotations

import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hold_state import OP_MARKER, apply, describe, load, save, state_path  # noqa: E402

PREFIX = "nautilus hold hook: "
INVOKES_HOLD = re.compile(r"""\bhold\.py["']?\s+["']?(?:add|done)\b""")


def emit(obj: dict) -> None:
    json.dump(obj, sys.stdout)
    sys.stdout.write("\n")


def output_text(response) -> str:
    if isinstance(response, str):
        return response
    if isinstance(response, dict):
        return "\n".join(v for k in ("stdout", "output") if isinstance(v := response.get(k), str))
    return ""


def main() -> int:
    try:
        payload = json.loads(sys.stdin.read())
    except (json.JSONDecodeError, ValueError):
        return 0
    if not isinstance(payload, dict):
        return 0
    tool_input = payload.get("tool_input") or {}
    command = tool_input.get("command") if isinstance(tool_input, dict) else None
    if not isinstance(command, str) or not INVOKES_HOLD.search(command):
        return 0

    ops = []
    for line in output_text(payload.get("tool_response")).splitlines():
        if line.startswith(OP_MARKER):
            try:
                op = json.loads(line[len(OP_MARKER):])
            except ValueError:
                continue
            if isinstance(op, dict):
                ops.append(op)
    if not ops:
        return 0

    session = payload.get("session_id")
    if not isinstance(session, str) or not session:
        emit({"systemMessage": PREFIX + "the payload carries no session_id; the hold "
                                        "request was NOT applied."})
        return 0
    agent = payload.get("agent_id") if isinstance(payload.get("agent_id"), str) else None
    path = state_path(session, agent)
    state = load(path)
    results = [apply(state, op) for op in ops]
    try:
        save(path, state)
    except OSError as exc:
        emit({"systemMessage": PREFIX + f"could not write {path} ({type(exc).__name__}); "
                                        "the hold request was NOT applied."})
        return 0

    owner = f"subagent {agent}" if agent else "this session"
    context = (PREFIX + "; ".join(results) + f". Open holds for {owner}:\n" + describe(state))
    emit({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": context}})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

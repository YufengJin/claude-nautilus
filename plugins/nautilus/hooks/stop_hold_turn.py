#!/usr/bin/env python3
"""Stop / SubagentStop: refuse to end the turn while this session holds an open wait.

Why this exists. Four sft-campaign sessions ended their turn "while training runs"
with a status report and never evaluated anything; prose alone did not hold that
line. So a session that has decided "this turn is pointless without result X" can
say so mechanically with `hold.py add`, and this hook keeps the turn open until it
says `hold.py done`.

Only explicit holds count, and only the caller's own. The state is the
`hold_state.py` file for this payload's `session_id` -- plus `agent_id` on a
SubagentStop -- so another session in the same working directory, or the main
thread's hold, never blocks this stop. (The previous version read a shared
`<cwd>/.nautilus/hold-turn` that a keyword match on `nohup`/`flock`/... wrote; in
three weeks it blocked 643 stops, many of them in sessions that had registered
nothing.)

A block is not a wall: after BLOCK_CAP consecutive blocks the hold is dropped with
a warning, so a model that cannot act on the message does not loop. Resolving every
hold deletes the file, which resets the counter.

Hooks exist on Claude Code and OpenCode only; nothing may depend on this one.
Exit status is always 0; the block is `decision: "block"` on stdout.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hold_state import describe, load, save, state_path  # noqa: E402

PREFIX = "nautilus hold-turn hook: "
# Holds are for waits of minutes, not hours: 12 blocks of a 10-minute foreground wait
# is two hours, past which the work should have been reported and handed on.
BLOCK_CAP = 12
HOLD_CMD = f'python3 "{Path(__file__).resolve().parent / "hold.py"}"'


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

    session = payload.get("session_id")
    if not isinstance(session, str) or not session:
        return 0
    agent = payload.get("agent_id") if isinstance(payload.get("agent_id"), str) else None
    if payload.get("hook_event_name") == "SubagentStop" and not agent:
        return 0  # cannot tell which subagent this is; never borrow the main thread's hold
    path = state_path(session, agent)
    if not path.is_file():
        return 0
    state = load(path)
    if not state["waits"]:
        path.unlink(missing_ok=True)
        return 0

    state["blocks"] += 1
    if state["blocks"] > BLOCK_CAP:
        waits = describe(state)
        state["waits"] = []
        save(path, state)
        emit({"systemMessage": PREFIX + f"{BLOCK_CAP} stops were blocked and the holds "
                                        f"below are still open; they were dropped and this "
                                        f"stop allowed. The awaited work has NOT been "
                                        f"reported:\n{waits}"})
        return 0
    try:
        save(path, state)
    except OSError:
        pass

    reason = (
        f"{PREFIX}this turn registered waits it has not resolved "
        f"(block {state['blocks']} of {BLOCK_CAP}):\n{describe(state)}\n\n"
        "Either wait for the result with ONE foreground command that blocks until the "
        "'done when' condition holds (give it the longest timeout the host allows; no "
        "short polling loop of separate calls), then act on it; or, if the wait turned out "
        "to be long or input only the user can give is missing, report the start evidence, "
        "log path, completion marker and next step instead.\n"
        f"Then release: `{HOLD_CMD} done <n|all>` as a command of its own."
    )
    emit({"decision": "block", "reason": reason})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

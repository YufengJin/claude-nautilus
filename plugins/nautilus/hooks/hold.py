#!/usr/bin/env python3
"""Explicitly hold the turn until a result exists, or release that hold.

    python3 "${CLAUDE_PLUGIN_ROOT}/hooks/hold.py" add "<what is awaited> | done when: <file or condition>"
    python3 "${CLAUDE_PLUGIN_ROOT}/hooks/hold.py" done <n[,n...]|all>
    python3 "${CLAUDE_PLUGIN_ROOT}/hooks/hold.py" list

Register a hold only when this turn is pointless without the result -- a smoke of a
few minutes, an eval of a quarter hour. Work measured in hours is started, reported
(start evidence, log path, completion marker, next step) and picked up later; it is
not held.

This script does not write the hold itself: it validates the request and prints one
`nautilus-hold-op:` line. The PostToolUse hook `posttool_hold.py` applies that line
once the command has actually run, using the hook payload's session and subagent
identity, which a plain shell command cannot see. Run it as a command of its own (not
chained), so a failure elsewhere does not drop the request. On a host without hooks
nothing is registered and the line is just a note.
"""

from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hold_state import OP_MARKER, describe, load, owner_paths  # noqa: E402

USAGE = __doc__.split("\n\n")[1]


def main(argv: list[str]) -> int:
    if not argv or argv[0] not in ("add", "done", "list"):
        print(USAGE, file=sys.stderr)
        return 2
    cmd, rest = argv[0], argv[1:]

    if cmd == "add":
        text = " ".join(rest).strip()
        if not text:
            print("hold.py add: say what is awaited and what proves it done", file=sys.stderr)
            return 2
        if "done when" not in text.lower():
            print("hold.py add: note -- no 'done when:' part; say which file or condition "
                  "ends the wait so the next stop can check it", file=sys.stderr)
        print(OP_MARKER + json.dumps({"op": "add", "text": text}, ensure_ascii=False))
        print("hold requested; the nautilus hook registers it for this session when this "
              "command returns. Release with `hold.py done <n|all>`.")
        return 0

    if cmd == "done":
        arg = ",".join(rest).replace(" ", "")
        if arg == "all":
            which: object = "all"
        else:
            try:
                which = sorted({int(x) for x in arg.split(",") if x})
            except ValueError:
                which = []
            if not which:
                print("hold.py done: give hold numbers (see `hold.py list`) or `all`",
                      file=sys.stderr)
                return 2
        print(OP_MARKER + json.dumps({"op": "done", "which": which}))
        print("release requested; applied when this command returns.")
        return 0

    session = os.environ.get("CLAUDE_CODE_SESSION_ID")
    if not session:
        print("hold.py list: CLAUDE_CODE_SESSION_ID is not set, so this session's holds "
              "cannot be found from a shell; the Stop hook still sees them.")
        return 0
    paths = owner_paths(session)
    if not paths:
        print("no open holds in this session")
        return 0
    for path in paths:
        owner = path.stem.split("--", 1)
        print(("main thread" if len(owner) == 1 else f"subagent {owner[1]}") + ":")
        print(describe(load(path)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

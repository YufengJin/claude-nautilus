#!/usr/bin/env python3
"""SubagentStart / SubagentStop / Stop: append one JSON line per event.

What this is for. The question "did the agent delegate at all, and to what?" had
no answer in any archived run -- it was reconstructed by reading transcripts.
`SubagentStart` carries `agent_type`, so one line per event answers it directly
and cheaply.

The previous version read `.agent`, which is not a field any payload carries, so
that column was always empty. It also built its no-`jq` fallback line by string
concatenation and spliced an unquoted value into the middle of it, which emitted
text that is not JSON at all -- and since the whole append was
`2>/dev/null || true`, nothing ever reported the corruption. Everything here
goes through `json.dumps`, so a record is either well-formed or absent.

Hooks exist on Claude Code and OpenCode only, and this one is an observation
with no effect on the run.

Exit status is always 0. `Stop` and `SubagentStop` treat exit 2 as blocking, and
an audit log is never a reason to stop a session.
"""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

FIELDS = (
    "hook_event_name",
    "session_id",
    "agent_id",
    "agent_type",
    "stop_reason",
    "model",
    "cwd",
    "transcript_path",
)

PREFIX = "nautilus audit hook: "


def log_path() -> Path:
    for candidate in (
        os.environ.get("CLAUDE_PLUGIN_DATA"),
        os.path.join(os.path.expanduser("~"), ".claude", "nautilus"),
        os.environ.get("TMPDIR") or "/tmp",
    ):
        if candidate:
            base = Path(candidate) / "audit"
            break
    else:  # pragma: no cover - the last candidate is a literal
        base = Path("/tmp/nautilus-audit")
    return base / f"{datetime.now(timezone.utc).strftime('%Y-%m-%d')}.jsonl"


def main() -> int:
    raw = sys.stdin.read()
    try:
        payload = json.loads(raw)
    except (json.JSONDecodeError, ValueError) as exc:
        json.dump({"systemMessage": PREFIX + f"payload was not valid JSON ({exc}); "
                                             "no record written."}, sys.stdout)
        return 0
    if not isinstance(payload, dict):
        json.dump({"systemMessage": PREFIX + "payload was not an object; no record "
                                             "written."}, sys.stdout)
        return 0

    record = {"ts": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    for field in FIELDS:
        value = payload.get(field)
        # Only scalars: `last_assistant_message` and friends would put a whole
        # turn in the log, and this file is meant to be greppable.
        if isinstance(value, (str, int, float, bool)):
            record[field] = value

    target = log_path()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError as exc:
        json.dump(
            {"systemMessage": PREFIX + f"could not append to {target} "
                                       f"({type(exc).__name__}: {exc}); this event was "
                                       "not recorded."},
            sys.stdout,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

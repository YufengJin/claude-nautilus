"""Shared state for explicit turn holds: one JSON file per session (and subagent).

A hold says "this turn must not end before X exists". It is registered only by an
explicit `hold.py add`, applied by `posttool_hold.py` after that command actually
ran, and read by `stop_hold_turn.py`. Nothing is written into the working
directory: the state lives under `CLAUDE_PLUGIN_DATA` (the same place
`posttool_fold_output.py` keeps folded output), keyed by the hook payload's
`session_id` plus `agent_id` when the event comes from a subagent. So a hold in
one session never blocks another session that shares its cwd, and a main-thread
hold never blocks a subagent (SubagentStop always carries `agent_id`).

File shape: {"waits": ["..."], "blocks": n}. A file with no waits is deleted,
which is also what resets the block counter.
"""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

# A session that ended with an open hold leaves its file behind; nothing reads it
# again once the session is gone, so files older than this are swept on write.
STALE_SECONDS = 3 * 24 * 3600
OP_MARKER = "nautilus-hold-op: "


def state_dir() -> Path:
    for candidate in (
        os.environ.get("CLAUDE_PLUGIN_DATA"),
        os.path.join(os.path.expanduser("~"), ".claude", "nautilus"),
        os.environ.get("TMPDIR") or "/tmp",
    ):
        if candidate:
            return Path(candidate) / "holds"
    return Path("/tmp/nautilus-holds")  # pragma: no cover - the last candidate is a literal


def _safe(part: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]", "-", part)[:80]


def state_path(session_id: str, agent_id: str | None = None) -> Path:
    name = _safe(session_id)
    if agent_id:
        name += "--" + _safe(agent_id)
    return state_dir() / f"{name}.json"


def owner_paths(session_id: str) -> list[Path]:
    """Every hold file of one session: the main thread's and each subagent's."""
    base = state_dir()
    if not base.is_dir():
        return []
    stem = _safe(session_id)
    return sorted(p for p in base.glob(f"{stem}*.json")
                  if p.stem == stem or p.stem.startswith(stem + "--"))


def load(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"waits": [], "blocks": 0}
    waits = [w for w in data.get("waits", []) if isinstance(w, str) and w.strip()]
    blocks = data.get("blocks", 0)
    return {"waits": waits, "blocks": blocks if isinstance(blocks, int) else 0}


def save(path: Path, state: dict) -> None:
    """Write the state, or delete the file when no wait is left (that clears the counter)."""
    if not state["waits"]:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    _sweep(path.parent)


def _sweep(base: Path) -> None:
    cutoff = time.time() - STALE_SECONDS
    for p in base.glob("*.json"):
        try:
            if p.stat().st_mtime < cutoff:
                p.unlink()
        except OSError:
            pass


def apply(state: dict, op: dict) -> str:
    """Apply one op from `hold.py` to `state` in place; return what happened, in words."""
    if op.get("op") == "add":
        text = str(op.get("text", "")).strip()
        if not text:
            return "nothing added (empty text)"
        if text not in state["waits"]:
            state["waits"].append(text)
        state["blocks"] = 0  # a new wait gets a fresh budget
        return f"hold #{state['waits'].index(text) + 1} registered: {text}"
    if op.get("op") == "done":
        which = op.get("which")
        if which == "all":
            n = len(state["waits"])
            state["waits"] = []
            return f"all {n} hold(s) resolved"
        if isinstance(which, list):
            drop = {i for i in which if isinstance(i, int) and 1 <= i <= len(state["waits"])}
            state["waits"] = [w for i, w in enumerate(state["waits"], 1) if i not in drop]
            missing = sorted(set(which) - drop)
            msg = f"resolved {len(drop)} hold(s)"
            return msg + (f"; no such number: {missing}" if missing else "")
    return f"unknown op {op!r}; nothing changed"


def describe(state: dict) -> str:
    if not state["waits"]:
        return "no open holds"
    return "\n".join(f"  {i}. {w}" for i, w in enumerate(state["waits"], 1))

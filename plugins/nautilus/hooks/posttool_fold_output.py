#!/usr/bin/env python3
"""PostToolUse on Bash: fold a huge command output down to head / errors / tail.

Why this file is the one that mattered. The previous version began with
`command -v jq || { echo '{"continue": true}'; exit 0; }`, and `jq` is not
installed in the eval images. So on every cell it allowed everything through
*before it had even looked at the command*, and printed nothing anywhere to say
it had done so. A nineteen-thousand-line build log went into the context window
untouched, which is the opposite of the hook's entire purpose, and the only
symptom was a session that ran out of room early.

Two further things it got wrong, independent of `jq`:

* It returned `decision: "block"` to replace output. `block` is the deny verb;
  on PostToolUse the tool has already run, so blocking cannot un-print anything.
  The field that actually replaces a tool result is
  `hookSpecificOutput.updatedToolOutput`, and it is validated against the tool's
  own output schema -- which is why the replacement below is built by copying
  the incoming `tool_response` and swapping its text, rather than by inventing
  a shape.
* It discarded what it folded away. Here the full text is written to a file
  first and the fold names that path, so a build failure fifty lines deep is
  still reachable with `grep`.

Hooks exist on Claude Code and OpenCode only. On the other hosts the output
simply arrives whole, so nothing may depend on this.

Exit status is always 0; PostToolUse cannot block. Every degraded path emits a
`systemMessage`, because a silent no-op here is invisible until the context is
already gone.
"""

from __future__ import annotations

import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

# Commands whose output is routinely thousands of lines of progress noise. A
# deliberate `cat`/`sed -n`/`grep` is never folded: the model asked for those
# bytes, and second-guessing that is how a hook starts costing turns.
NOISY = re.compile(
    r"""
    \b(?:
        docker\s+(?:build|buildx|compose|pull|push)
      | docker-compose
      | pytest
      | uv\s+(?:sync|pip|run|build)
      | pip\d?\s+install
      | conda\s+(?:install|create|env)
      | apt(?:-get)?\s+(?:install|update|upgrade)
      | (?:python\d?[\w./]*\s+)?setup\.py
      | c?make\b
      | ninja\b
      | git\s+clone
      | run_eval | run_smoke | run_train | train\.py
    )\b
    """,
    re.VERBOSE,
)

# A matched command is folded above this. Anything is folded above the hard cap:
# a `find /` that returns a million paths burns the window just as effectively
# as a build log, and the full text is preserved either way.
SOFT_LINES, SOFT_CHARS = 300, 40_000
HARD_LINES, HARD_CHARS = 1_200, 160_000

# Hook output strings are capped at 10,000 characters by the host. Staying well
# under it keeps the three slices intact instead of losing the tail to a
# truncation we do not control.
SLICE_CHARS = 2_400
HEAD_LINES, TAIL_LINES, ERROR_LINES = 60, 60, 30

# Lines worth surfacing out of the middle. Deliberately anchored: a bare
# "error" matched every `--fail-fast` flag and every package named *fail*, which
# made the old ERRORS slice mostly noise.
INTERESTING = re.compile(
    r"(?:^|[\s:])(?:ERROR|FAILED|FAIL|Traceback|fatal|panic|Killed|"
    r"[A-Za-z_]*Error|No space left|CUDA out of memory|"
    r"cannot open shared object file|command not found)\b",
    re.IGNORECASE,
)

PREFIX = "nautilus output-folding hook: "
TEXT_KEYS = ("stdout", "output", "content", "text", "result")


def emit(obj: dict) -> None:
    json.dump(obj, sys.stdout)
    sys.stdout.write("\n")


def log_dir() -> Path:
    """Somewhere durable to keep the unfolded text.

    `CLAUDE_PLUGIN_DATA` survives plugin updates and is exported to every hook;
    the others are fallbacks for hosts that do not set it.
    """
    for candidate in (
        os.environ.get("CLAUDE_PLUGIN_DATA"),
        os.path.join(os.path.expanduser("~"), ".claude", "nautilus"),
        os.environ.get("TMPDIR") or "/tmp",
    ):
        if candidate:
            return Path(candidate) / "tool-output"
    return Path("/tmp/nautilus-tool-output")


def save(text: str, session: str, tool_use_id: str) -> tuple[str | None, str | None]:
    """Return (path, error). Exactly one is None."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    safe = re.sub(r"[^A-Za-z0-9_.-]", "-", f"{session[:12]}-{tool_use_id[-12:]}") or "output"
    target = log_dir() / f"{stamp}-{safe}.log"
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8", errors="replace")
    except OSError as exc:
        return None, f"{type(exc).__name__}: {exc}"
    return str(target), None


def clip(lines: list[str], limit: int = SLICE_CHARS) -> str:
    out = "\n".join(lines)
    if len(out) <= limit:
        return out
    return out[: limit - 20].rstrip() + "\n[... slice clipped]"


def fold(text: str, saved_at: str | None, save_error: str | None) -> str:
    lines = text.splitlines()
    head = clip(lines[:HEAD_LINES])
    tail = clip(lines[-TAIL_LINES:])
    middle = lines[HEAD_LINES:-TAIL_LINES] if len(lines) > HEAD_LINES + TAIL_LINES else []
    hits = [ln for ln in middle if INTERESTING.search(ln)][:ERROR_LINES]
    errors = clip(hits) if hits else "(no error-shaped line between the slices above)"

    if saved_at:
        where = (
            f"Full output kept at {saved_at} -- read or grep it rather than re-running "
            "the command."
        )
    else:
        where = (
            f"Full output could NOT be saved ({save_error}); everything outside these "
            "slices is gone. Re-run with output redirected to a file if you need it."
        )

    return (
        f"[nautilus] {len(lines)} lines / {len(text)} chars folded by the plugin's "
        f"PostToolUse hook.\n{where}\n"
        f"\n=== first {min(HEAD_LINES, len(lines))} lines ===\n{head}\n"
        f"\n=== error-shaped lines from the middle ===\n{errors}\n"
        f"\n=== last {min(TAIL_LINES, len(lines))} lines ===\n{tail}\n"
    )


def replace(response, folded: str):
    """Rebuild the tool response with its text swapped.

    The replacement is checked against the tool's own output schema, and a
    mismatch is discarded with an error. Copying the incoming object is the only
    way to be shape-correct for every tool and every version, so a shape this
    does not recognise is reported rather than guessed at.
    """
    if isinstance(response, str):
        return folded, None
    if isinstance(response, dict):
        new = dict(response)
        hit = next((k for k in TEXT_KEYS if isinstance(new.get(k), str)), None)
        if hit is None:
            return None, f"tool_response has none of {TEXT_KEYS}"
        new[hit] = folded
        for other in TEXT_KEYS:
            # stderr is folded into the replacement text, so leaving the original
            # in place would put back most of what was just removed.
            if other != hit and isinstance(new.get(other), str):
                new[other] = ""
        if isinstance(new.get("stderr"), str):
            new["stderr"] = ""
        return new, None
    return None, f"tool_response is {type(response).__name__}, not an object or a string"


def main() -> int:
    raw = sys.stdin.read()
    try:
        payload = json.loads(raw)
    except (json.JSONDecodeError, ValueError) as exc:
        emit({"systemMessage": PREFIX + f"payload was not valid JSON ({exc}); output "
                                        "passed through unfolded."})
        return 0
    if not isinstance(payload, dict):
        emit({"systemMessage": PREFIX + "payload was not an object; output passed "
                                        "through unfolded."})
        return 0

    # "Every degraded path emits a `systemMessage`" -- see the module
    # docstring -- and this one did not. It is the ONE path a host-side
    # payload change would take: drop `tool_response` from Bash PostToolUse
    # and folding stops for every tool at once, silently, until a pytest log
    # has already filled the context.
    #
    # ABSENT and NULL are told apart on purpose. A missing key means the
    # payload is not the shape this hook was written against, which is worth
    # saying every time. An explicit null means the tool produced nothing,
    # which is ordinary and would be pure noise to announce.
    if "tool_response" not in payload:
        emit({"systemMessage": PREFIX + "payload carries no `tool_response` key; "
                                        "output passed through unfolded. If this "
                                        "repeats, the host's PostToolUse payload "
                                        "shape has changed and folding is off."})
        return 0
    response = payload["tool_response"]
    if response is None:
        return 0

    if isinstance(response, str):
        text = response
    elif isinstance(response, dict):
        text = "".join(
            response[k] for k in ("stdout", "stderr") if isinstance(response.get(k), str)
        ) or next(
            (response[k] for k in TEXT_KEYS if isinstance(response.get(k), str)), ""
        )
    else:
        emit({"systemMessage": PREFIX + f"tool_response is {type(response).__name__}; "
                                        "output passed through unfolded."})
        return 0

    if not text:
        return 0

    line_count = text.count("\n") + 1
    command = ""
    tool_input = payload.get("tool_input")
    if isinstance(tool_input, dict) and isinstance(tool_input.get("command"), str):
        command = tool_input["command"]

    noisy = bool(command) and bool(NOISY.search(command))
    over_soft = line_count > SOFT_LINES or len(text) > SOFT_CHARS
    over_hard = line_count > HARD_LINES or len(text) > HARD_CHARS
    if not ((noisy and over_soft) or over_hard):
        return 0

    saved_at, save_error = save(
        text,
        str(payload.get("session_id") or "nosession"),
        str(payload.get("tool_use_id") or "notool"),
    )
    folded = fold(text, saved_at, save_error)
    updated, shape_error = replace(response, folded)

    if updated is None:
        emit({"systemMessage": PREFIX + f"cannot rebuild the tool result ({shape_error}); "
                                        f"{line_count} lines passed through unfolded."})
        return 0

    out: dict = {
        "hookSpecificOutput": {
            "hookEventName": "PostToolUse",
            "updatedToolOutput": updated,
        }
    }
    if save_error:
        out["systemMessage"] = PREFIX + (
            f"folded {line_count} lines but could not save the full output "
            f"({save_error}); the folded-away text is unrecoverable."
        )
    emit(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

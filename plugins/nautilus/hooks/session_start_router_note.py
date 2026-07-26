#!/usr/bin/env python3
"""SessionStart: one line telling the model that nautilus exists and where to start.

Hooks run on Claude Code and OpenCode only, so nothing here may be load-bearing:
everything this injects is also stated in `nautilus-router`'s own description,
which every host reads. This is a nudge, not a mechanism.

It deliberately does *not* report registry counts. Doing that meant grepping
`mcp/nautilus/data/*.yaml`, which is the one thing the router tells the model
never to do -- the plugin's own hook was breaking the plugin's own rule, and the
counts it produced went stale the moment the MCP server's filtering changed.
The router says to ask the server; the server is the answer.

Exit status is always 0. SessionStart cannot block, and a hook that fails
silently is the defect this rewrite exists to remove, so every degraded path
emits a `systemMessage` the user actually sees.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROUTER = "nautilus-router"

NOTE = (
    "[nautilus] This session has the nautilus plugin. For anything involving a "
    "robot-learning repo, a simulation benchmark, a GPU container image, a policy "
    f"server or a policy evaluation, open the `{ROUTER}` skill first -- it names the "
    "other skills and carries the rules that hold across all of them -- then open "
    "the skill it routes to, in the same turn. The router resolves an unnamed repo, "
    "policy or dataset by looking at the working directory; it is not a place to stop "
    "and ask."
)


def plugin_root() -> Path | None:
    """Where the plugin was installed. Claude Code exports this to every hook."""
    env = os.environ.get("CLAUDE_PLUGIN_ROOT")
    if env:
        return Path(env)
    # Fall back to this file's own location: hooks/ -> plugin root. Correct for a
    # `--plugin-dir` run, where the variable is set anyway, and harmless otherwise.
    return Path(__file__).resolve().parent.parent


def main() -> int:
    root = plugin_root()
    skill = root / "skills" / ROUTER / "SKILL.md" if root else None

    if skill is None or not skill.is_file():
        # Naming a skill that is not installed sends the model looking for
        # something that does not exist, which costs a turn and teaches it to
        # distrust the rest of the plugin. Say so instead.
        json.dump(
            {
                "systemMessage": (
                    f"nautilus SessionStart hook: `{ROUTER}` is not installed at "
                    f"{skill if skill else '<unknown plugin root>'}; skipping the "
                    "session note. The plugin's skills may not be loaded."
                )
            },
            sys.stdout,
        )
        return 0

    json.dump(
        {
            "hookSpecificOutput": {
                "hookEventName": "SessionStart",
                "additionalContext": NOTE,
            }
        },
        sys.stdout,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Fail if a component's `description` exceeds this repo's own budget.

The description is the only text a host shows the model when it chooses a
component, and nothing about an overlong one looks wrong: it still installs and
validates. The spec caps it at 1024 characters (enforced by `skills-ref`); this
repo's budget is 500, because a description that needs more is describing the
implementation rather than the trigger. Checked for skills, commands and agents.

Finding nothing to check is a failure, not a pass.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import yaml

DEFAULT_MAX_CHARS = 500

# lib/ci/check_description_budget.py -> lib/ci -> lib -> the plugin root.
PLUGIN_ROOT = Path(__file__).resolve().parents[2]


def components(root: Path) -> list[Path]:
    return (
        sorted(root.glob("skills/*/SKILL.md"))
        + sorted(root.glob("commands/*.md"))
        + sorted(root.glob("agents/*.md"))
    )


def description_of(path: Path) -> str | None:
    """The parsed `description`, or None when the file has no frontmatter.

    Parsed, not regexed: a folded block scalar (`>-`) read line by line measures
    as the two characters of the fold marker.
    """
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---"):
        return None
    parts = re.split(r"^---[ \t\r]*$", text, maxsplit=2, flags=re.MULTILINE)
    if len(parts) < 3:
        return None
    data = yaml.safe_load(parts[1]) or {}
    value = data.get("description")
    return value if isinstance(value, str) else None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("root", nargs="?", default=PLUGIN_ROOT, type=Path)
    ap.add_argument("--max-chars", type=int, default=DEFAULT_MAX_CHARS)
    args = ap.parse_args(argv)
    root = Path(args.root)

    found = components(root)
    if not found:
        print(f"description budget: FAIL no components found under {root}", file=sys.stderr)
        print("      A gate that checks nothing must not report success.", file=sys.stderr)
        return 1

    failures = 0
    checked = 0
    for path in found:
        desc = description_of(path)
        if desc is None:
            continue
        checked += 1
        n = len(desc)
        if n > args.max_chars:
            failures += 1
            print(f"FAIL  {n:>4} chars  {path.relative_to(root)}", file=sys.stderr)
            print(
                f"      over the house budget of {args.max_chars} by {n - args.max_chars}. "
                "A description this long is describing implementation, not the trigger; "
                "the spec's 1024 cap will not catch it.",
                file=sys.stderr,
            )
        else:
            print(f"ok    {n:>4} chars ({100 * n / args.max_chars:5.1f}% of budget)  {path.relative_to(root)}")

    if not checked:
        print("description budget: FAIL no component carried a description", file=sys.stderr)
        return 1

    print(f"description budget: {checked} checked, {failures} over {args.max_chars}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())

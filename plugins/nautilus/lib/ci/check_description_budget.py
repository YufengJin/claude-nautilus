#!/usr/bin/env python3
"""Fail if a component's `description` exceeds this repo's own budget.

The `description` is the only text a host shows the model when it decides which
component to load. It is therefore the single highest-leverage string in the
repo — and the one with the least feedback, because nothing about an
overlong description looks wrong. The component still installs, still validates,
still appears in every listing.

The spec's cap is 1024 characters and `skills-ref` enforces that. This repo's
own rule is 500, on the grounds that a description which needs more than that is
describing implementation rather than the trigger. Nothing enforced the house
rule: `STATUS.md` records serve-policy sitting at 519 characters, and says
plainly that "every validator passed it".

`tests/test_host_adapters.py` checks the 1024 spec cap, and only for commands
and agents. This checks the house number, and for skills too.

Finding nothing to check is a failure, not a pass.

Exit status: 0 if every component was found and fits, 1 otherwise.
"""

from __future__ import annotations

import argparse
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

    Parsed rather than regexed: every description in this repo is a folded
    block scalar (`>-`), so a line-oriented read returns the two characters of
    the fold marker and reports a 492-character description as 2.
    """
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---"):
        return None
    parts = text.split("---", 2)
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

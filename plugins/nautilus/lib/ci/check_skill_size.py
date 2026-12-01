#!/usr/bin/env python3
"""Fail if any SKILL.md body exceeds 8192 bytes or 500 lines.

Measured on the body; the frontmatter is metadata the host parses, not text the
model reads as instructions. The byte cap is there so the whole body reaches the
model on every host; 500 lines is the point at which material belongs in
`references/`.

The remedy is never denser prose: move whole sections into
`references/<topic>.md` and replace each with a pointer saying *when* to read it.
A criterion that guards against a silent failure stays in the body or in a
reference its step always opens.

Finding no SKILL.md is a failure, not a pass; the default root resolves from this
file, not the working directory.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

DEFAULT_MAX_BYTES = 8192
DEFAULT_MAX_LINES = 500

# lib/ci/check_skill_size.py -> lib/ci -> lib -> the plugin root.
PLUGIN_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_ROOTS = [PLUGIN_ROOT / "skills"]


def body_of(raw: bytes) -> bytes:
    """Everything after the YAML frontmatter, or the whole file if there is none."""
    if not raw.startswith(b"---"):
        return raw
    parts = re.split(rb"^---[ \t\r]*$", raw, maxsplit=2, flags=re.MULTILINE)
    return parts[2] if len(parts) == 3 else raw


def find_skills(roots: list[Path]) -> list[Path]:
    found: list[Path] = []
    for root in roots:
        if root.is_file() and root.name == "SKILL.md":
            found.append(root)
        elif root.is_dir():
            found.extend(sorted(root.rglob("SKILL.md")))
    return found


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    # `type=Path` is NOT applied to an argparse default -- the default object is
    # handed back verbatim -- so the default must already be a list of Path.
    ap.add_argument("roots", nargs="*", default=DEFAULT_ROOTS, type=Path)
    ap.add_argument("--max-bytes", type=int, default=DEFAULT_MAX_BYTES)
    ap.add_argument("--max-lines", type=int, default=DEFAULT_MAX_LINES)
    args = ap.parse_args(argv)

    roots = [Path(r) for r in args.roots] or DEFAULT_ROOTS
    skills = find_skills(roots)
    if not skills:
        print(
            "skill size: FAIL no SKILL.md found under "
            + ", ".join(str(r) for r in roots),
            file=sys.stderr,
        )
        print(
            "      A gate that checks nothing must not report success. Either the "
            "roots are wrong or the skills are missing.",
            file=sys.stderr,
        )
        return 1

    failures = 0
    for path in skills:
        raw = body_of(path.read_bytes())
        n_bytes = len(raw)
        n_lines = raw.count(b"\n") + (0 if raw.endswith(b"\n") or not raw else 1)
        over_bytes = n_bytes > args.max_bytes
        over_lines = n_lines > args.max_lines
        flag = "FAIL" if (over_bytes or over_lines) else "ok  "
        pct = 100 * n_bytes / args.max_bytes
        print(f"{flag}  {n_bytes:>6} B ({pct:5.1f}% of cap)  {n_lines:>4} lines  {path}")

        if not (over_bytes or over_lines):
            continue
        failures += 1
        if over_bytes:
            print(
                f"      over the {args.max_bytes} B cap by {n_bytes - args.max_bytes} B"
                " -- a host may silently drop the tail",
                file=sys.stderr,
            )
        if over_lines:
            print(
                f"      over the {args.max_lines} line cap by {n_lines - args.max_lines} lines",
                file=sys.stderr,
            )
        refs = path.parent / "references"
        hint = "move whole sections into" if refs.is_dir() else "create"
        print(
            f"      fix: {hint} {refs}/"
            "<topic>.md and replace each with a pointer stating when to read it",
            file=sys.stderr,
        )

    print(f"skill size: {len(skills)} checked, {failures} over budget")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Fail if any SKILL.md exceeds the Codex CLI truncation budget.

Codex hard-truncates a skill body above 8 KB. It does not warn, and neither the
author nor the running model can tell that the tail is gone -- a skill whose
verification checklist lives in the last kilobyte simply stops having one. No
published skill linter checks this, which is why it lives here.

500 lines is the companion limit: a body that long is unreadable even when it
fits, and it is the point at which the material belongs in `references/` loaded
on a stated trigger.

The remedy is never a smaller font. Move whole sections into
`references/<topic>.md` and replace them with a pointer that says *when* to read
it. Gotchas stay inline: an agent cannot recognise the trigger for a gotcha it
has not read.

Exit status: 0 if every skill fits, 1 otherwise.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

DEFAULT_MAX_BYTES = 8192
DEFAULT_MAX_LINES = 500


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
    ap.add_argument("roots", nargs="*", default=["skills"], type=Path)
    ap.add_argument("--max-bytes", type=int, default=DEFAULT_MAX_BYTES)
    ap.add_argument("--max-lines", type=int, default=DEFAULT_MAX_LINES)
    args = ap.parse_args(argv)

    skills = find_skills([Path(r) for r in (args.roots or ["skills"])])
    if not skills:
        print("skill size: no SKILL.md found (nothing to check)")
        return 0

    failures = 0
    for path in skills:
        raw = path.read_bytes()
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
                f"      over the {args.max_bytes} B Codex cap by {n_bytes - args.max_bytes} B"
                " -- Codex will silently drop the tail",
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
            f"      fix: {hint} {refs.relative_to(Path.cwd()) if refs.is_absolute() else refs}/"
            "<topic>.md and replace each with a pointer stating when to read it",
            file=sys.stderr,
        )

    print(f"skill size: {len(skills)} checked, {failures} over budget")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())

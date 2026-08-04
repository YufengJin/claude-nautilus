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

Finding nothing to check is a failure, not a pass. This script used to default
its root to the relative path `skills`, which stopped resolving the day the
components moved under `plugins/nautilus/`; run from the repo root it printed
"no SKILL.md found (nothing to check)" and exited 0. A gate that reports success
because it looked in the wrong place is worse than no gate. The default is now
derived from this file's own location, and an empty result set exits 1.

The budget is measured on the **body**, not the file. Every statement of this
rule in the repo says "body" -- AGENTS.md:87, CONTRIBUTING.md:42, README.md:145
-- but this script measured `path.read_bytes()`, frontmatter included. At the
margin that is not a rounding difference: it is the whole of a ~520-byte
`description`, and it had four of the six skills sitting within 62 bytes of the
cap while their bodies had half a kilobyte to spare. Shaving prose to satisfy a
mis-measured budget is the worst available outcome, so the measurement is fixed
rather than the prose.

A caveat that belongs with the number, measured against codex-cli 0.145.0 on
2026-08-04 and reproducible with the two commands below: this Codex does not
inline a skill body into the model's context at all. `codex debug prompt-input`
renders each skill as a name, a description and a *file locator*, and a run
told not to read files sees zero of a 9.5 KB body's markers. Whatever version
the 8 KB truncation was observed on, the mechanism is not observable on this
one -- so the cap currently rests on the 500-line readability rule and on token
cost, not on a cliff anyone can point at today. It is left at 8192 because
lowering or raising a safety number on a single observation is precisely the
mistake this repo has already paid for once; changing it needs its own evidence
and its own commit.

    cd $(mktemp -d) && mkdir -p .codex/skills/x   # then write an oversized SKILL.md
    codex debug prompt-input | head -c 2000       # locators, not bodies

Exit status: 0 if at least one skill was found and every one fits, 1 otherwise.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

DEFAULT_MAX_BYTES = 8192
DEFAULT_MAX_LINES = 500

# lib/ci/check_skill_size.py -> lib/ci -> lib -> the plugin root.
PLUGIN_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_ROOTS = [PLUGIN_ROOT / "skills"]


def body_of(raw: bytes) -> bytes:
    """Everything after the YAML frontmatter, or the whole file if there is none.

    The frontmatter is metadata the host parses; it is not part of the body the
    budget is about, and `description` alone accounts for most of it.
    """
    if not raw.startswith(b"---"):
        return raw
    parts = raw.split(b"---", 2)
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

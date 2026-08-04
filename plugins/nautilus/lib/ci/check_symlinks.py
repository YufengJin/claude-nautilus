#!/usr/bin/env python3
"""Fail if any committed symlink is absolute, escapes the repo, or dangles.

The plugin ships one skills tree and reaches it from several places by link, so
a link is load-bearing packaging rather than a convenience. Three ways they go
wrong, all silent:

* **absolute** -- resolves on the author's machine and nowhere else. A user who
  installs the plugin gets a link into a path that does not exist for them.
* **escaping the repo** -- `../../..` walks out and picks up whatever happens to
  sit beside the checkout, which is a different file for every user.
* **dangling** -- the target was renamed and the link was not. Reading through it
  raises, and the caller usually reports "skill not found" rather than
  "broken link".

This check used to be nine lines of inline bash inside
`.github/workflows/validate.yml`, and it covered exactly two of the links --
`.agents/skills` and `.claude/skills`. The six per-skill `.mcp.json` links and
the registry `_schema.json` link were unchecked, and none of it could be run
locally, so `CONTRIBUTING.md`'s "run them locally exactly as CI does" block was
missing this check entirely. It walks the whole tree now.

Finding nothing to check is a failure, not a pass: this repo has links by
design, so zero links means the walk is looking in the wrong place.

Exit status: 0 if at least one link was found and all are well-formed, 1 else.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

# lib/ci/check_symlinks.py -> lib/ci -> lib -> plugin root -> plugins -> repo.
REPO_ROOT = Path(__file__).resolve().parents[4]

#: Not ours: virtualenvs are full of absolute links by construction, and git's
#: own directory is not packaging.
SKIP_DIRS = {".git", ".venv", "node_modules", "__pycache__"}


def walk_symlinks(root: Path) -> list[Path]:
    found: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        here = Path(dirpath)
        # A symlink to a directory shows up in dirnames, not filenames.
        for name in list(dirnames) + filenames:
            p = here / name
            if p.is_symlink():
                found.append(p)
        dirnames[:] = [d for d in dirnames if not (here / d).is_symlink()]
    return sorted(found)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("root", nargs="?", default=REPO_ROOT, type=Path)
    args = ap.parse_args(argv)
    root = Path(args.root).resolve()

    links = walk_symlinks(root)
    if not links:
        print(f"symlinks: FAIL no symlinks found under {root}", file=sys.stderr)
        print(
            "      This repo links its skills tree into the host-specific "
            "directories by design; finding none means the walk is wrong.",
            file=sys.stderr,
        )
        return 1

    failures = 0
    for link in links:
        target = os.readlink(link)
        rel = link.relative_to(root)
        problems: list[str] = []

        if os.path.isabs(target):
            problems.append(f"absolute target {target!r} — resolves only on the machine that made it")

        resolved = (link.parent / target).resolve()
        try:
            resolved.relative_to(root)
        except ValueError:
            problems.append(f"target escapes the repo: {resolved}")

        if not resolved.exists():
            problems.append(f"dangling: {target!r} does not exist")

        if problems:
            failures += 1
            print(f"FAIL  {rel} -> {target}", file=sys.stderr)
            for p in problems:
                print(f"      {p}", file=sys.stderr)
        else:
            print(f"ok    {rel} -> {target}")

    print(f"symlinks: {len(links)} checked, {failures} broken")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())

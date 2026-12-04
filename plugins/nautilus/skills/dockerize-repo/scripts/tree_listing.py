#!/usr/bin/env python3
"""Save a listing of a repo's tree, or print how the tree differs from it.

Usage:
    python3 tree_listing.py save <repo>   # writes <repo>/.nautilus/tree-base.txt
    python3 tree_listing.py diff <repo>   # one line per difference

Every path under <repo> is listed relative to it, except `.git/` and
`.nautilus/`. Files and links carry type, size and ctime (a link also its
target); a directory carries only its path, with a trailing `/`.

`diff` prints `added <path>`, `removed <path>` or `changed <path>`, sorted,
and nothing when the tree is unchanged.

Exit status: 0 on success, 2 when the repo is not a directory or `diff`
finds no saved listing.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

BASE = ".nautilus/tree-base.txt"
SKIP = {".git", ".nautilus"}


def listing(repo: Path) -> dict[str, str]:
    entries: dict[str, str] = {}
    for root, dirs, files in os.walk(repo):
        rel = Path(root).relative_to(repo)
        if rel == Path("."):
            dirs[:] = [d for d in dirs if d not in SKIP]
        for name in dirs + files:
            path = Path(root) / name
            st = path.lstat()
            key = (rel / name).as_posix()
            if path.is_symlink():
                entries[key] = f"l {st.st_size} {st.st_ctime_ns} {os.readlink(path)}"
            elif path.is_dir():
                entries[key + "/"] = "d"
            else:
                entries[key] = f"f {st.st_size} {st.st_ctime_ns}"
    return entries


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("action", choices=["save", "diff"])
    ap.add_argument("repo", type=Path)
    args = ap.parse_args()

    repo = args.repo.resolve()
    if not repo.is_dir():
        print(f"error: {repo} is not a directory", file=sys.stderr)
        return 2
    base = repo / BASE
    now = listing(repo)

    if args.action == "save":
        base.parent.mkdir(exist_ok=True)
        base.write_text("".join(f"{k}\t{v}\n" for k, v in sorted(now.items())))
        print(f"wrote {base} ({len(now)} entries)")
        return 0

    if not base.is_file():
        print(f"error: {base} missing; run `save` first", file=sys.stderr)
        return 2
    before = dict(line.split("\t", 1) for line in base.read_text().splitlines())
    for key in sorted(before.keys() | now.keys()):
        if key not in now:
            print(f"removed {key}")
        elif key not in before:
            print(f"added {key}")
        elif before[key] != now[key]:
            print(f"changed {key}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

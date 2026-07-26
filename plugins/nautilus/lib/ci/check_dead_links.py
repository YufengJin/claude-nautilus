#!/usr/bin/env python3
"""Fail if a Markdown file points at a repo path that does not exist.

Progressive disclosure only works if the pointer resolves. A skill that says
"read references/egl.md when the smoke test fails with libEGL.so.1" is worse
than saying nothing when that file was renamed: the agent burns a turn, finds
nothing, and improvises. The previous plugin accumulated fourteen such
references, including one to a command file that had been deleted.

Checked: Markdown inline links `[text](target)`, reference definitions
`[label]: target`, and autolinks `<target>`. External schemes (http, https,
mailto, ...) are not fetched. Bare anchors (`#section`) are skipped.

Exit status: 0 if every local link resolves, 1 otherwise.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from urllib.parse import unquote

SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "build", "dist"}
EXTERNAL = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")

# Inline links and images: [text](target "title")
INLINE = re.compile(r"(?<!\\)!?\[[^\]]*\]\(\s*<?([^)\s>]+)>?(?:\s+[\"'(][^)]*)?\s*\)")
# Reference definitions: [label]: target
REFDEF = re.compile(r"^\s{0,3}\[[^\]]+\]:\s*<?([^\s>]+)>?", re.MULTILINE)
# Autolinks that look like relative paths: <./foo.md>, <../bar/baz.md>.
# Deliberately excludes `/`-rooted targets, because `</a>` -- an ordinary HTML
# close tag, which Markdown allows inline -- is indistinguishable from one.
AUTOLINK = re.compile(r"<(\.{1,2}/[^<>\s]+)>")

# Fenced code blocks are documentation of commands, not navigation.
FENCE = re.compile(r"^\s*(```|~~~)", re.MULTILINE)


def strip_fences(text: str) -> str:
    out, inside, marker = [], False, ""
    for line in text.splitlines():
        m = FENCE.match(line)
        if m and not inside:
            inside, marker = True, m.group(1)
            out.append("")
            continue
        if inside and line.strip().startswith(marker):
            inside = False
            out.append("")
            continue
        out.append("" if inside else line)
    return "\n".join(out)


def extract_targets(text: str) -> list[str]:
    body = strip_fences(text)
    targets: list[str] = []
    for pattern in (INLINE, REFDEF, AUTOLINK):
        targets.extend(pattern.findall(body))
    return targets


def resolve(target: str, source: Path, repo_root: Path) -> Path | None:
    """Return the path a link should resolve to, or None if it is not checkable."""
    target = target.strip()
    if not target or target.startswith("#") or EXTERNAL.match(target):
        return None
    path_part = unquote(target.split("#", 1)[0].split("?", 1)[0])
    if not path_part:
        return None
    if path_part.startswith("/"):
        return repo_root / path_part.lstrip("/")
    return source.parent / path_part


def iter_markdown(roots: list[Path]):
    for root in roots:
        if root.is_file():
            yield root
            continue
        for path in sorted(root.rglob("*.md")):
            if any(part in SKIP_DIRS for part in path.parts):
                continue
            yield path


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("roots", nargs="*", default=["."], type=Path)
    ap.add_argument(
        "--repo-root",
        type=Path,
        default=Path.cwd(),
        help="base for absolute (/-rooted) links; defaults to the current directory",
    )
    args = ap.parse_args(argv)

    repo_root = args.repo_root.resolve()
    broken: list[tuple[Path, str]] = []
    checked = 0

    for source in iter_markdown([Path(r) for r in (args.roots or ["."])]):
        for target in extract_targets(source.read_text(encoding="utf-8", errors="replace")):
            dest = resolve(target, source, repo_root)
            if dest is None:
                continue
            checked += 1
            if not dest.exists():
                broken.append((source, target))

    print(f"dead links: {checked} local links checked, {len(broken)} broken")
    for source, target in broken:
        print(f"FAIL  {source}\n      -> {target}", file=sys.stderr)
    return 1 if broken else 0


if __name__ == "__main__":
    raise SystemExit(main())

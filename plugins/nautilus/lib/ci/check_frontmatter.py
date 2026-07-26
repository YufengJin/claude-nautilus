#!/usr/bin/env python3
"""Fail if any Markdown file's YAML frontmatter does not parse into a mapping.

This gate exists because of a real, expensive bug. `commands/benchmark.md` and
`commands/policy.md` once carried

    argument-hint: [list a|b] | [submit] | <name>

Unquoted `[` opens a YAML flow sequence and the trailing `|` is read as a
block-scalar indicator, so the whole frontmatter block failed to parse. Claude
Code does not error on that -- it loads the file with *empty* metadata. The
slash command still worked when a human typed it, but the model had no
description to match on, so the plugin's two registry entry points were
invisible to autonomous selection for months.

Nothing else catches this: `claude plugin validate` stops at the manifest,
`skills-ref` only looks at `skills/`, and pytest never opens a prompt.

Exit status: 0 if every file parses, 1 otherwise.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import yaml

DELIMITER = "---"
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "build", "dist"}


def split_frontmatter(text: str) -> str | None:
    """Return the raw frontmatter block, or None if the file has none.

    A file "has frontmatter" only if its very first line is exactly `---`.
    A file that opens with `---` but never closes it is a defect, not an
    absence: we return the rest of the file so the YAML parser reports it.
    """
    lines = text.splitlines()
    if not lines or lines[0].strip() != DELIMITER:
        return None
    for i in range(1, len(lines)):
        if lines[i].strip() == DELIMITER:
            return "\n".join(lines[1:i])
    return "\n".join(lines[1:])


def check_file(path: Path) -> tuple[str, str | None]:
    """Return (status, detail). status is 'ok', 'none', or 'fail'."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return "fail", f"unreadable: {exc}"

    block = split_frontmatter(text)
    if block is None:
        return "none", None
    if not block.strip():
        return "fail", "frontmatter block is empty"

    try:
        parsed = yaml.safe_load(block)
    except yaml.YAMLError as exc:
        detail = str(exc).replace("\n", " ")
        return "fail", f"YAML error: {detail}"

    if parsed is None:
        return "fail", "frontmatter parsed to null"
    if not isinstance(parsed, dict):
        return "fail", f"frontmatter parsed to {type(parsed).__name__}, expected a mapping"
    return "ok", ", ".join(sorted(str(k) for k in parsed))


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
        "--require-frontmatter",
        action="store_true",
        help="also fail on Markdown files that have no frontmatter at all",
    )
    ap.add_argument("-v", "--verbose", action="store_true", help="list files that parse cleanly")
    args = ap.parse_args(argv)

    failures: list[tuple[Path, str]] = []
    parsed = missing = 0

    for path in iter_markdown(args.roots or [Path(".")]):
        status, detail = check_file(path)
        if status == "fail":
            failures.append((path, detail or "unknown"))
        elif status == "none":
            missing += 1
            if args.require_frontmatter:
                failures.append((path, "no frontmatter block"))
        else:
            parsed += 1
            if args.verbose:
                print(f"ok    {path}  [{detail}]")

    print(f"frontmatter: {parsed} parsed, {missing} without frontmatter, {len(failures)} failed")
    for path, detail in failures:
        print(f"FAIL  {path}\n      {detail}", file=sys.stderr)
    if failures:
        print(
            "\nFix: quote any value containing [ ] { } | : > & * # or a leading -,\n"
            '     e.g.  argument-hint: "[list all] | [submit] | <name>"',
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Fail if any Markdown file's YAML frontmatter does not parse into a mapping.

Claude Code does not error on unparseable frontmatter; it loads the file with
empty metadata, so a command or skill keeps working when typed but has no
description for the model to select on. An unquoted `argument-hint: [a|b]` is
enough: `[` opens a flow sequence. `claude plugin validate`, `skills-ref` and
pytest do not catch it.

Unterminated frontmatter fails. Finding no Markdown at all is a failure, not a
pass.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import yaml

DELIMITER = "---"
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "build", "dist"}

# lib/ci/check_frontmatter.py -> lib/ci -> lib -> plugin root -> plugins -> repo.
DEFAULT_ROOTS = [Path(__file__).resolve().parents[4]]


class UnterminatedFrontmatter(ValueError):
    """Opened with `---` and never closed (the rest of the file often parses as a mapping)."""


def split_frontmatter(text: str) -> str | None:
    """Return the raw frontmatter block, or None if the first line is not `---`.

    Raises UnterminatedFrontmatter when the block never closes.
    """
    lines = text.splitlines()
    if not lines or lines[0].strip() != DELIMITER:
        return None
    for i in range(1, len(lines)):
        if lines[i].strip() == DELIMITER:
            return "\n".join(lines[1:i])
    raise UnterminatedFrontmatter(
        f"opens with {DELIMITER!r} on line 1 and never closes it "
        f"({len(lines)} lines read). Frontmatter needs a closing {DELIMITER!r}."
    )


def check_file(path: Path) -> tuple[str, str | None]:
    """Return (status, detail). status is 'ok', 'none', or 'fail'."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return "fail", f"unreadable: {exc}"

    try:
        block = split_frontmatter(text)
    except UnterminatedFrontmatter as exc:
        return "fail", str(exc)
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
    # argparse does not apply `type` to a default, so the default is already Paths.
    ap.add_argument("roots", nargs="*", default=DEFAULT_ROOTS, type=Path)
    args = ap.parse_args(argv)

    roots = [Path(r) for r in args.roots] or DEFAULT_ROOTS
    failures: list[tuple[Path, str]] = []
    parsed = missing = 0

    for path in iter_markdown(roots):
        status, detail = check_file(path)
        if status == "fail":
            failures.append((path, detail or "unknown"))
        elif status == "none":
            missing += 1
        else:
            parsed += 1

    if parsed + missing + len(failures) == 0:
        print(
            "frontmatter: FAIL no Markdown found under "
            + ", ".join(str(r) for r in roots),
            file=sys.stderr,
        )
        return 1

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

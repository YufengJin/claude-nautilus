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

Nothing else catches this: `claude plugin validate` stops at the manifest when a
marketplace manifest sits beside it, `skills-ref` only looks at `skills/`, and
pytest never opens a prompt.

Finding no Markdown at all is a failure, not a pass -- the same reasoning as the
sibling gates. A checker that reports success because it looked in the wrong
directory is the failure mode this whole `lib/ci/` directory exists to prevent.

Exit status: 0 if files were found and every one parses, 1 otherwise.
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
    """Opened with `---` and never closed.

    Its own type so the caller reports the real cause. Handing the rest of
    the file to PyYAML instead produced a clean parse of a valid mapping and
    an exit code of 0.
    """


def split_frontmatter(text: str) -> str | None:
    """Return the raw frontmatter block, or None if the file has none.

    A file "has frontmatter" only if its very first line is exactly `---`.

    Unterminated frontmatter raises. It used to return the rest of the file
    "so the YAML parser reports it", and the YAML parser mostly did not: a
    file opening `---` with `title: foo` and no closing delimiter is a
    perfectly valid mapping, so PyYAML accepted it and the gate passed. That
    is a guarantee stated in a docstring and enforced by nothing -- and a CI
    gate that cannot fail on malformed input is worse than no gate, because
    it is read as proof.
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
    # `type=Path` is NOT applied to an argparse default: with `nargs="*"` the
    # default object is returned verbatim, so a `default=["."]` yields a list of
    # `str` and every `Path` method downstream raises AttributeError. Keep the
    # default a list of Path, and re-wrap below for the explicit-argument case.
    ap.add_argument("roots", nargs="*", default=DEFAULT_ROOTS, type=Path)
    ap.add_argument(
        "--require-frontmatter",
        action="store_true",
        help="also fail on Markdown files that have no frontmatter at all",
    )
    ap.add_argument("-v", "--verbose", action="store_true", help="list files that parse cleanly")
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
            if args.require_frontmatter:
                failures.append((path, "no frontmatter block"))
        else:
            parsed += 1
            if args.verbose:
                print(f"ok    {path}  [{detail}]")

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

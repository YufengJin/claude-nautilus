#!/usr/bin/env python3
"""Fail if a Markdown file points at a repo path that does not exist.

Progressive disclosure only works if the pointer resolves: an agent told to read
a renamed reference burns a turn, finds nothing, and improvises.

Checked: inline links, reference definitions, relative autolinks, and
**backticked paths** -- the house style writes a pointer as prose with a
backticked path, not as a Markdown link. Most backticked paths name files in the
*user's* repo, so a token counts as a pointer only when its first segment is in
POINTER_ROOTS, directories that can only mean this repo. `scripts/` is absent on
purpose: every skill has one AND generates one in the target repo, so the token
is ambiguous and left to review. External schemes and bare anchors are skipped.

A pointer is resolved against the file's own directory, its skill root, the
plugin root, then the repo root; it is broken only if none of them has it.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from urllib.parse import unquote

SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "build", "dist"}
EXTERNAL = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")

# lib/ci/check_dead_links.py -> lib/ci -> lib -> plugin root -> plugins -> repo.
PLUGIN_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_ROOTS = [REPO_ROOT]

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

# Backticked spans, single-backtick only. A doubled fence is code, handled above.
BACKTICK = re.compile(r"(?<!`)`([^`\n]+)`(?!`)")

# First path segment of a backticked token that can only mean *this* repo.
# Anything else is assumed to name the user's repo and is not checked. Adding a
# name here is a claim that no skill will ever write that directory into a
# target repo -- check before you add one.
POINTER_ROOTS = {
    ".agents",
    ".claude",
    ".claude-plugin",
    ".codex-plugin",
    ".github",
    "agents",
    "assets",
    "commands",
    "evals",
    "hooks",
    "lib",
    "mcp",
    "plugins",
    "references",
    "skills",
}

# A pointer names a file, so it ends in an extension we ship. This also filters
# out prose like `references/` used as a bare directory mention.
POINTER_EXTENSIONS = (
    ".md",
    ".py",
    ".sh",
    ".json",
    ".yaml",
    ".yml",
    ".toml",
    ".template",
    ".snippet",
)

# Shell, glob and placeholder syntax: a token containing any of these is an
# example command or a pattern, not a path to a file that must exist.
NOT_A_PATH = set("*?${}<>|()[]\"'`\\ \t")


def backtick_pointers(text: str) -> list[str]:
    """Backticked tokens that assert a file exists in this repo."""
    out: list[str] = []
    for token in BACKTICK.findall(strip_fences(text)):
        token = token.strip()
        if "/" not in token or NOT_A_PATH & set(token):
            continue
        if not token.endswith(POINTER_EXTENSIONS):
            continue
        head = token.split("/", 1)[0]
        if head not in POINTER_ROOTS:
            continue
        out.append(token)
    return out


def skill_root(source: Path) -> Path | None:
    """The skill directory a file belongs to, if any: nearest ancestor with a SKILL.md."""
    for parent in source.resolve().parents:
        if (parent / "SKILL.md").is_file():
            return parent
        if parent == PLUGIN_ROOT:
            break
    return None


def resolve_pointer(token: str, source: Path) -> Path | None:
    """First location a backticked pointer resolves to, or None if it resolves nowhere.

    The bases are the anchors a model would try, in order: a reference doc
    addresses its siblings from the skill root, not from itself.
    """
    bases = [source.parent, skill_root(source), PLUGIN_ROOT, REPO_ROOT]
    for base in bases:
        if base is not None and (base / token).exists():
            return base / token
    return None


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
    # `type=Path` is not applied to an argparse default, so keep it Paths.
    ap.add_argument("roots", nargs="*", default=DEFAULT_ROOTS, type=Path)
    ap.add_argument(
        "--repo-root",
        type=Path,
        default=REPO_ROOT,
        help="base for absolute (/-rooted) Markdown links",
    )
    args = ap.parse_args(argv)

    roots = [Path(r) for r in args.roots] or DEFAULT_ROOTS
    repo_root = args.repo_root.resolve()
    broken: list[tuple[Path, str, str]] = []
    checked = pointers = 0

    for source in iter_markdown(roots):
        text = source.read_text(encoding="utf-8", errors="replace")

        for target in extract_targets(text):
            dest = resolve(target, source, repo_root)
            if dest is None:
                continue
            checked += 1
            if not dest.exists():
                broken.append((source, target, "markdown link"))

        for token in backtick_pointers(text):
            pointers += 1
            if resolve_pointer(token, source) is None:
                broken.append((source, token, "backticked pointer"))

    if checked + pointers == 0:
        print(
            "dead links: FAIL nothing checked under " + ", ".join(str(r) for r in roots),
            file=sys.stderr,
        )
        return 1

    print(
        f"dead links: {checked} markdown links + {pointers} backticked pointers "
        f"checked, {len(broken)} broken"
    )
    for source, target, kind in broken:
        print(f"FAIL  {source}\n      -> {target}  ({kind})", file=sys.stderr)
    return 1 if broken else 0


if __name__ == "__main__":
    raise SystemExit(main())

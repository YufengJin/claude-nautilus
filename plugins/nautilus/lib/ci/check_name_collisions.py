#!/usr/bin/env python3
"""Fail if two plugin components claim the same name, or a skill is misnamed.

Two things go wrong when names collide:

* Codex does not merge same-named skills -- both appear in the listing, and the
  model picks one at random. Claude Code resolves the collision by load order,
  which differs between a `--plugin-dir` run and a marketplace install, so the
  bug reproduces on one machine and not the other.
* OpenCode and `skills-ref` both require a skill's frontmatter `name` to equal
  its directory name, and both require the spec's identifier grammar
  (`^[a-z0-9]+(-[a-z0-9]+)*$`, <= 64 chars). A skill that violates either is
  dropped silently rather than reported.

Component names are collected from `skills/*/SKILL.md` (frontmatter `name`),
`commands/*.md` and `agents/*.md` (frontmatter `name`, else the file stem).
Commands and agents live in different namespaces on Claude Code, so a command
and an agent may share a name; two agents may not.

Collecting zero components is a failure, not a pass. The default plugin root was
once the relative path `.`, so running this from the repo root found no
`skills/`, `commands/` or `agents/` at all, printed "0 components checked" and
exited 0. The default is now derived from this file's own location and an empty
collection exits 1.

Exit status: 0 if components were found and all names are unique and
well-formed, 1 otherwise.
"""

from __future__ import annotations

import argparse
import re
import sys
import unicodedata
from collections import defaultdict
from pathlib import Path

import yaml

NAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
MAX_NAME_LEN = 64

# lib/ci/check_name_collisions.py -> lib/ci -> lib -> the plugin root.
DEFAULT_PLUGIN_ROOT = Path(__file__).resolve().parents[2]


def frontmatter(path: Path) -> dict:
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            try:
                data = yaml.safe_load("\n".join(lines[1:i]))
            except yaml.YAMLError:
                return {}
            return data if isinstance(data, dict) else {}
    return {}


def collect(plugin_root: Path) -> tuple[dict[str, list[tuple[str, Path]]], list[str]]:
    """Return (namespace -> [(name, path)]), plus malformed-name problems."""
    buckets: dict[str, list[tuple[str, Path]]] = defaultdict(list)
    problems: list[str] = []

    skills_dir = plugin_root / "skills"
    if skills_dir.is_dir():
        for skill_md in sorted(skills_dir.glob("*/SKILL.md")):
            directory = skill_md.parent.name
            meta = frontmatter(skill_md)
            name = str(meta.get("name") or "").strip()
            if not name:
                problems.append(f"{skill_md}: frontmatter has no `name`")
                name = directory
            normalized = unicodedata.normalize("NFKC", name)
            if normalized != directory:
                problems.append(
                    f"{skill_md}: name '{name}' must equal its directory name '{directory}'"
                )
            if not NAME_RE.match(normalized):
                problems.append(
                    f"{skill_md}: name '{name}' must match ^[a-z0-9]+(-[a-z0-9]+)*$"
                )
            if len(normalized) > MAX_NAME_LEN:
                problems.append(f"{skill_md}: name '{name}' exceeds {MAX_NAME_LEN} characters")
            buckets["skill"].append((normalized, skill_md))

    for namespace in ("commands", "agents"):
        directory = plugin_root / namespace
        if not directory.is_dir():
            continue
        for md in sorted(directory.rglob("*.md")):
            meta = frontmatter(md)
            name = str(meta.get("name") or md.stem).strip()
            if not NAME_RE.match(unicodedata.normalize("NFKC", name)):
                problems.append(f"{md}: name '{name}' must match ^[a-z0-9]+(-[a-z0-9]+)*$")
            buckets[namespace].append((name, md))

    return buckets, problems


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("plugin_root", nargs="?", default=DEFAULT_PLUGIN_ROOT, type=Path)
    ap.add_argument(
        "--fail-on-duplicates",
        action="store_true",
        default=True,
        help="exit non-zero on a duplicate name (default)",
    )
    ap.add_argument(
        "--warn-only", dest="fail_on_duplicates", action="store_false",
        help="report duplicates but exit 0",
    )
    args = ap.parse_args(argv)

    plugin_root = Path(args.plugin_root)
    buckets, problems = collect(plugin_root)

    if not any(buckets.values()):
        print(
            f"name collisions: FAIL no skills, commands or agents found under {plugin_root}",
            file=sys.stderr,
        )
        print(
            "      A gate that checks nothing must not report success. Pass the "
            "plugin root (the directory containing skills/, commands/ and agents/).",
            file=sys.stderr,
        )
        return 1

    duplicates: list[str] = []
    total = 0
    for namespace, entries in sorted(buckets.items()):
        total += len(entries)
        seen: dict[str, list[Path]] = defaultdict(list)
        for name, path in entries:
            seen[name].append(path)
        for name, paths in sorted(seen.items()):
            if len(paths) > 1:
                joined = "\n      ".join(str(p) for p in paths)
                duplicates.append(f"{namespace} name '{name}' claimed by:\n      {joined}")

    print(
        f"name collisions: {total} components checked, "
        f"{len(duplicates)} duplicate names, {len(problems)} malformed names"
    )
    for problem in problems:
        print(f"FAIL  {problem}", file=sys.stderr)
    for duplicate in duplicates:
        print(f"FAIL  {duplicate}", file=sys.stderr)

    if problems:
        return 1
    if duplicates and args.fail_on_duplicates:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

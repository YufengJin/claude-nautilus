#!/usr/bin/env python3
"""Generate the router's skill inventory from the plugin's own skills tree.

The list exists once, inside `SKILL.md` between two markers, produced from each
skill's own `description` frontmatter, so it cannot drift from the skills. A
skill that changes what it is for changes one file; `--write` propagates it.

The skills directory is resolved from the plugin manifest (`.codex-plugin/plugin.json`
declares `"skills"`), so moving the tree moves this script's target too.

Usage
-----
    skill_inventory.py                    print the inventory to stdout
    skill_inventory.py --write SKILL.md   rewrite the marked block in place
    skill_inventory.py --check SKILL.md   exit 1 if the block is stale
    skill_inventory.py --check SKILL.md --strict
                                          also exit 1 if a rostered skill is missing or
                                          a description has no "Use when" clause

Exit status: 0 on success, 1 if a check fails, 2 on a usage or layout error.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import yaml

BEGIN = "<!-- BEGIN skill-inventory: scripts/skill_inventory.py -->"
END = "<!-- END skill-inventory -->"

# This skill is the file the table lives in; listing itself is noise.
SELF = "nautilus-router"

# The skills nautilus is meant to ship, in the order a task moves through them.
# This roster is *only* an ordering and a completeness check -- every word of
# user-facing text in the table comes from the installed skill's own description.
# An unrostered skill still appears, alphabetically, after these.
ROSTER = [
    "dockerize-repo",
    "package-benchmark",
    "serve-policy",
    "train-policy",
    "cross-eval",
    "sft-campaign",
]

# The router is loaded on every task, so its inventory is a signpost, not a summary.
# Routing detail belongs in the Routing section; the clause only has to be recognisable.
# Below roughly 60 the clauses stop being recognisable and stop earning their bytes.
MAX_CLAUSE = 64


USE_WHEN = re.compile(r"\buse (?:this skill )?when(?:ever)?\b", re.IGNORECASE)


def plugin_root(start: Path) -> Path:
    """Walk up from this script to the directory holding the plugin manifests."""
    for candidate in [start, *start.parents]:
        if (candidate / ".codex-plugin").is_dir() or (candidate / ".claude-plugin").is_dir():
            return candidate
    raise SystemExit(f"error: no plugin manifest found above {start}")


def skills_dir(root: Path) -> Path:
    """Resolve the skills tree from the manifest, defaulting to `skills/`."""
    manifest = root / ".codex-plugin" / "plugin.json"
    declared = "./skills/"
    if manifest.is_file():
        try:
            declared = json.loads(manifest.read_text()).get("skills", declared)
        except (json.JSONDecodeError, OSError):
            pass  # a malformed manifest is check_frontmatter's problem, not ours
    return (root / declared.lstrip("./")).resolve()


def frontmatter(text: str) -> dict[str, str]:
    """Parse a `---` delimited frontmatter block into a flat string mapping.

    Unparseable YAML yields {} rather than raising: check_frontmatter.py is the
    gate for that, and a neighbour's broken file must not stop the listing.
    """
    if not text.startswith("---"):
        return {}
    end = text.find("\n---", 3)
    if end == -1:
        return {}
    block = text[text.find("\n") + 1 : end + 1]

    try:
        loaded = yaml.safe_load(block)
    except yaml.YAMLError:
        return {}
    if not isinstance(loaded, dict):
        return {}
    return {str(k): str(v) for k, v in loaded.items() if v is not None}


def clause(description: str) -> str:
    """Reduce a description to the trigger half of it, short enough for one line.

    House style requires every description to carry a "Use when ..." clause, so
    that is the cut point ("Use whenever" and "Use this skill when" too). Falling
    back to the first sentence keeps a non-conforming skill visible rather than
    blank.
    """
    text = " ".join(description.split())
    match = USE_WHEN.search(text)
    if match:
        text = text[match.end() :].lstrip(" :,")
    else:
        text = re.split(r"(?<=[.!?])\s", text, maxsplit=1)[0]
    text = text.rstrip(" .")
    if len(text) > MAX_CLAUSE:
        text = text[:MAX_CLAUSE].rsplit(" ", 1)[0].rstrip(" ,;:-") + "…"
    if text[:1].isupper() and text[1:2].islower():
        text = text[0].lower() + text[1:]
    return text


def collect(root: Path) -> tuple[list[tuple[str, str]], list[str]]:
    """Return (rows, problems) — rows in roster order, then extras alphabetically."""
    found: dict[str, str] = {}
    problems: list[str] = []
    tree = skills_dir(root)
    for skill in sorted(p for p in tree.glob("*/SKILL.md")):
        meta = frontmatter(skill.read_text(encoding="utf-8"))
        name = meta.get("name") or skill.parent.name
        if name == SELF:
            continue
        description = " ".join(meta.get("description", "").split())
        if not USE_WHEN.search(description):
            problems.append(f"the description of '{name}' has no \"Use when\" clause")
        found[name] = clause(description)

    order = [n for n in ROSTER if n in found]
    order += sorted(n for n in found if n not in ROSTER)
    problems += [f"rostered skill '{n}' is not installed" for n in ROSTER if n not in found]
    return [(n, found[n]) for n in order], problems


def render(rows: list[tuple[str, str]]) -> str:
    """A bullet list, not a table: same information, no column padding to pay for."""
    if not rows:
        return "No other nautilus skill is installed here. Say so rather than improvising one."
    return "\n".join(f"- `{name}` — {clause_text}" for name, clause_text in rows)


def splice(text: str, block: str) -> str:
    start, stop = text.find(BEGIN), text.find(END)
    if start == -1 or stop == -1 or stop < start:
        raise SystemExit(f"error: markers {BEGIN} / {END} not found in target")
    return text[: start + len(BEGIN)] + "\n" + block + "\n" + text[stop:]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--write", metavar="FILE", type=Path, help="rewrite the block in FILE")
    mode.add_argument("--check", metavar="FILE", type=Path, help="fail if FILE is stale")
    parser.add_argument(
        "--strict", action="store_true",
        help="with --check, also fail on a missing roster skill or \"Use when\" clause",
    )
    args = parser.parse_args()

    root = plugin_root(Path(__file__).resolve().parent)
    rows, problems = collect(root)
    block = render(rows)

    for problem in problems:
        print(f"{'FAIL' if args.check and args.strict else 'warning:'} {problem}", file=sys.stderr)

    if args.write:
        target = args.write
        target.write_text(splice(target.read_text(encoding="utf-8"), block), encoding="utf-8")
        print(f"wrote {len(rows)} row(s) to {target}")
    elif args.check:
        current = args.check.read_text(encoding="utf-8")
        if splice(current, block) != current:
            print(
                f"FAIL {args.check} inventory is stale.\n"
                f"     Fix: python3 {Path(__file__).name} --write {args.check}",
                file=sys.stderr,
            )
            return 1
        print(f"ok   {args.check} inventory matches {len(rows)} installed skill(s)")
    else:
        print(block)

    return 1 if (args.check and args.strict and problems) else 0


if __name__ == "__main__":
    sys.exit(main())

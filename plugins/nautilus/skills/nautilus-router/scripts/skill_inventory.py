#!/usr/bin/env python3
"""Generate the router's skill inventory from the plugin's own skills tree.

Why this is a script and not a table someone maintains: the previous version of
this plugin kept the same list in `README.md`, `CLAUDE.md` and the `/nautilus:help`
static block. All three drifted -- they advertised a `/nautilus:robot` that was a
stub, a `check.md` that had been deleted, and an `add-data-logger` skill whose
renderer was broken. Three copies of a list is three chances to be wrong.

There is now one copy, it lives inside `SKILL.md` between two markers, and it is
produced from each skill's *own* `description` frontmatter. A skill that changes
what it is for changes one file; running `--write` propagates it.

The skills directory is resolved from the plugin manifest (`.codex-plugin/plugin.json`
declares `"skills"`), so moving the tree moves this script's target too.

Usage
-----
    skill_inventory.py                    print the inventory to stdout
    skill_inventory.py --write SKILL.md   rewrite the marked block in place
    skill_inventory.py --check SKILL.md   exit 1 if the block is stale
    skill_inventory.py --check SKILL.md --strict
                                          also exit 1 if a rostered skill is missing

Exit status: 0 on success, 1 if a check fails, 2 on a usage or layout error.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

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
    "karpathy-guidelines",
]

# The router is loaded on every task, so its inventory is a signpost, not a summary.
# Routing detail belongs in the Routing section; the clause only has to be recognisable.
# Below roughly 60 the clauses stop being recognisable and stop earning their bytes.
MAX_CLAUSE = 64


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

    PyYAML when available; otherwise a reader that handles the two shapes
    spec-pure frontmatter can take -- a plain scalar and a folded/literal block.
    The fallback exists because this runs on whatever interpreter the host has,
    and a missing dependency must not turn the inventory into a hard failure.
    Unparseable YAML also falls through rather than raising: check_frontmatter.py
    is the gate for that, and a neighbour's broken file must not stop the router
    from listing everything else.
    """
    if not text.startswith("---"):
        return {}
    end = text.find("\n---", 3)
    if end == -1:
        return {}
    block = text[text.find("\n") + 1 : end + 1]

    try:
        import yaml

        loaded = yaml.safe_load(block)
        if isinstance(loaded, dict):
            return {str(k): str(v) for k, v in loaded.items() if v is not None}
        return {}
    except Exception:  # noqa: BLE001 - ImportError or any YAML error, same remedy
        pass

    out: dict[str, str] = {}
    lines = block.splitlines()
    i = 0
    while i < len(lines):
        match = re.match(r"^([A-Za-z][\w-]*):\s*(.*)$", lines[i])
        i += 1
        if not match:
            continue
        key, value = match.group(1), match.group(2).strip()
        if value[:1] in {">", "|"}:
            literal = value[0] == "|"
            body: list[str] = []
            while i < len(lines) and (not lines[i].strip() or lines[i][:1] in " \t"):
                body.append(lines[i].strip())
                i += 1
            out[key] = "\n".join(body) if literal else " ".join(w for w in body if w)
        else:
            out[key] = value.strip("'\"")
    return out


def clause(description: str) -> str:
    """Reduce a description to the trigger half of it, short enough for one line.

    House style requires every description to carry a "Use when ..." clause, so
    that is the cut point ("Use whenever" and "Use this skill when" too). Falling
    back to the first sentence keeps a non-conforming skill visible rather than
    blank.
    """
    text = " ".join(description.split())
    match = re.search(r"\buse (?:this skill )?when(?:ever)?\b", text, re.IGNORECASE)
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
    """Return (rows, missing) — rows in roster order, then extras alphabetically."""
    found: dict[str, str] = {}
    tree = skills_dir(root)
    for skill in sorted(p for p in tree.glob("*/SKILL.md")):
        meta = frontmatter(skill.read_text(encoding="utf-8"))
        name = meta.get("name") or skill.parent.name
        if name == SELF:
            continue
        found[name] = clause(meta.get("description", ""))

    order = [n for n in ROSTER if n in found]
    order += sorted(n for n in found if n not in ROSTER)
    missing = [n for n in ROSTER if n not in found]
    return [(n, found[n]) for n in order], missing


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
        "--strict", action="store_true", help="with --check, also fail on a missing roster skill"
    )
    args = parser.parse_args()

    root = plugin_root(Path(__file__).resolve().parent)
    rows, missing = collect(root)
    block = render(rows)

    for name in missing:
        print(f"warning: rostered skill '{name}' is not installed", file=sys.stderr)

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

    return 1 if (args.check and args.strict and missing) else 0


if __name__ == "__main__":
    sys.exit(main())

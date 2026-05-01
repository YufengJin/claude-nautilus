#!/usr/bin/env python3
"""Look up known troubleshoot recipes by symptom keyword / regex.

Scans every ``references/troubleshoot/TS-*.md`` for its YAML frontmatter
``symptom_signatures`` regex list, returns the TS-IDs whose regexes
match the user-supplied query.

Designed to be the first thing an env-generator / benchmark-generator /
policy-generator / model-finetune agent does when it hits a non-trivial
error — instead of re-deriving a fix from first principles, the agent
greps the existing 30+ recipes first.

Usage:
    python lookup.py "<error excerpt or keyword>" [--show-fix]

Exit codes:
    0  — at least one TS matched
    1  — no match (agent should derive from scratch and consider
         appending a new TS file)
    2  — usage error / library missing
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path


SCRIPT_DIR = Path(__file__).resolve().parent
PLUGIN_ROOT = SCRIPT_DIR.parent.parent  # scripts/troubleshoot/ -> scripts/ -> plugin root
TROUBLESHOOT_DIR = PLUGIN_ROOT / "references" / "troubleshoot"


def _split_frontmatter(text: str) -> tuple[str, str]:
    """Split a ``---\\n<yaml>\\n---\\n<body>`` markdown into (yaml, body).

    Returns ("", text) if no frontmatter present.
    """
    if not text.startswith("---\n"):
        return "", text
    end = text.find("\n---\n", 4)
    if end == -1:
        return "", text
    return text[4:end], text[end + 5:]


def _parse_frontmatter(yaml_text: str) -> dict:
    """Minimal frontmatter parser — handles only what TS-*.md actually uses.

    Recognised shapes (no try/except, must succeed on every TS file):
        ts_id: TS-XXX
        slug: kebab-case
        title: any string
        applies_to_tasks: [T02-render-base, T04-build]
        symptom_signatures:
          - regex: 'pattern1'
          - regex: 'pattern2'
        severity: hard-fail|warn|info

    Returns a dict with str fields plus ``symptom_signatures``: list[str].
    """
    out: dict = {"symptom_signatures": []}
    in_signatures = False
    for raw_line in yaml_text.splitlines():
        line = raw_line.rstrip()
        if not line.strip():
            in_signatures = False
            continue
        if in_signatures:
            # Either "  - regex: '<pat>'" or "- regex: \"<pat>\"" or a sibling top-level key
            m_single = re.match(r"\s*-\s*regex:\s*'(.*)'\s*$", line)
            m_double = re.match(r"\s*-\s*regex:\s*\"(.*)\"\s*$", line)
            if m_single:
                # YAML single-quoted: backslashes are literal (no escape interpretation).
                out["symptom_signatures"].append(m_single.group(1))
                continue
            if m_double:
                # YAML double-quoted: \\\\ → \\, \\\" → \", etc. Apply the standard
                # single-level unescape so author-time '\\.' becomes regex '\.'.
                raw = m_double.group(1)
                # Order matters: handle \\ first so we don't mis-process subsequent escapes.
                unescaped = raw.replace("\\\\", "\x00").replace("\\\"", "\"").replace("\\'", "'").replace("\x00", "\\")
                out["symptom_signatures"].append(unescaped)
                continue
            # Top-level key boundary → exit list mode and re-process this line
            in_signatures = False
        if line.startswith(" "):
            continue  # nested key under non-recognised parent — ignore
        if ":" in line:
            key, _, val = line.partition(":")
            key = key.strip()
            val = val.strip()
            if key == "symptom_signatures":
                in_signatures = True
                continue
            # strip optional surrounding quotes / list brackets
            if val.startswith("[") and val.endswith("]"):
                val = val
            elif (val.startswith("'") and val.endswith("'")) or \
                 (val.startswith('"') and val.endswith('"')):
                val = val[1:-1]
            out[key] = val
    return out


def _extract_fix_section(body: str, max_lines: int = 25) -> str:
    """Return the first chunk of body starting at ``## Fix`` (or empty).

    Truncates to ``max_lines`` so a lookup hit emits a digestible blurb
    rather than dumping the whole file.
    """
    m = re.search(r"^##\s+Fix\b.*$", body, re.MULTILINE)
    if not m:
        return ""
    snippet = body[m.start():]
    lines = snippet.splitlines()
    return "\n".join(lines[:max_lines])


def _load_library(directory: Path) -> list[dict]:
    """Walk every TS-*.md under ``directory`` → list of parsed dicts.

    Each dict has at minimum: ts_id, title, severity, symptom_signatures (list[str]),
    fix (str), path (str).
    """
    entries: list[dict] = []
    for path in sorted(directory.glob("TS-*.md")):
        text = path.read_text(errors="replace")
        yaml_text, body = _split_frontmatter(text)
        if not yaml_text:
            continue
        meta = _parse_frontmatter(yaml_text)
        if not meta.get("symptom_signatures"):
            continue
        try:
            meta["path"] = str(path.relative_to(PLUGIN_ROOT))
        except ValueError:
            # Library passed via --library that's outside the plugin root
            # (e.g. running through a different symlink). Fall back to absolute.
            meta["path"] = str(path)
        meta["fix"] = _extract_fix_section(body)
        entries.append(meta)
    return entries


def lookup(query: str, library: list[dict]) -> list[tuple[dict, str]]:
    """Return [(entry, matched_regex)] for every TS whose symptom regex matches query."""
    hits: list[tuple[dict, str]] = []
    for entry in library:
        for pat in entry["symptom_signatures"]:
            try:
                if re.search(pat, query, re.IGNORECASE):
                    hits.append((entry, pat))
                    break  # one hit per entry is enough
            except re.error:
                continue  # malformed regex — skip silently
    return hits


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Look up known troubleshoot recipes by symptom keyword/regex.",
    )
    parser.add_argument("query", help="Error excerpt or keyword to match (case-insensitive substring/regex).")
    parser.add_argument("--show-fix", action="store_true",
                        help="Also print the matching TS files' '## Fix' section blurb.")
    parser.add_argument("--library", type=Path, default=TROUBLESHOOT_DIR,
                        help=f"Override troubleshoot directory (default: {TROUBLESHOOT_DIR}).")
    args = parser.parse_args(argv)

    if not args.library.is_dir():
        print(f"ERROR: troubleshoot library not found at {args.library}", file=sys.stderr)
        return 2

    library = _load_library(args.library)
    if not library:
        print(f"ERROR: no TS-*.md files in {args.library}", file=sys.stderr)
        return 2

    hits = lookup(args.query, library)
    if not hits:
        print(f"no match for {args.query!r} (scanned {len(library)} entries).")
        print(f"if you derive a novel fix, consider appending a new TS-*.md to "
              f"{args.library.relative_to(PLUGIN_ROOT)}/.")
        return 1

    for entry, matched in hits:
        ts_id = entry.get("ts_id", "TS-?")
        title = entry.get("title", "")
        severity = entry.get("severity", "")
        path = entry.get("path", "")
        print(f"{ts_id}  [{severity}]  {title}")
        print(f"    matched regex: {matched}")
        print(f"    file: {path}")
        if args.show_fix and entry.get("fix"):
            print()
            for line in entry["fix"].splitlines():
                print(f"    {line}")
        print()
    return 0


if __name__ == "__main__":
    sys.exit(main())

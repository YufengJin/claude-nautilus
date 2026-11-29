#!/usr/bin/env python3
"""Fail if the four host manifests disagree about the same plugin.

    .claude-plugin/marketplace.json                Claude Code marketplace
    .agents/plugins/marketplace.json               Codex / OpenHands registration
    plugins/nautilus/.claude-plugin/plugin.json    Claude Code
    plugins/nautilus/.codex-plugin/plugin.json     Codex

`claude plugin validate` never opens the Codex files, so a one-sided edit (a
better description in one manifest only) makes the plugin introduce itself
differently per host, with no error anywhere. Parity is an explicit table, so a
field meant to differ (Codex's `interface`, the marketplace's `source`) is
silent by construction and a shared field that vanishes fails loudly.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

# lib/ci/check_manifest_parity.py -> lib/ci -> lib -> plugin root -> plugins -> repo
REPO_ROOT = Path(__file__).resolve().parents[4]

#: Where each manifest keeps the plugin's own record. A marketplace wraps it in
#: a `plugins` list; a plugin manifest is the record.
MANIFESTS: dict[str, tuple[str, str | None]] = {
    "marketplace(claude)": (".claude-plugin/marketplace.json", "plugins"),
    "marketplace(agents)": (".agents/plugins/marketplace.json", "plugins"),
    "plugin(claude)": ("plugins/nautilus/.claude-plugin/plugin.json", None),
    "plugin(codex)": ("plugins/nautilus/.codex-plugin/plugin.json", None),
}

#: Fields that describe the plugin itself and must therefore be identical
#: wherever they appear. A field absent from a manifest is not a failure --
#: marketplaces carry no `version`, and only Codex declares `skills`.
SHARED_FIELDS = ("name", "description", "displayName", "version", "license", "homepage")

#: Every one of these must appear in at least two manifests. Without this, the
#: gate would pass vacuously the moment a field stopped being written anywhere.
MUST_BE_SHARED = ("name", "description")


def record_of(doc: Any, container: str | None) -> dict[str, Any]:
    """The plugin's own record, with an `interface` block folded in.

    `displayName` sits on the record in one manifest and in `interface` in
    another; both describe the same plugin. The record wins on a conflict.
    """
    outer: dict[str, Any] = {}
    if isinstance(doc.get("interface"), dict):
        outer.update(doc["interface"])
    if container is None:
        return {**outer, **doc}
    entries = doc.get(container) or []
    if not entries:
        raise ValueError(f"`{container}` is empty — the manifest registers no plugin")
    return {**outer, **entries[0]}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("root", nargs="?", default=REPO_ROOT, type=Path)
    args = ap.parse_args(argv)
    root = Path(args.root)

    records: dict[str, dict[str, Any]] = {}
    for label, (rel, container) in MANIFESTS.items():
        path = root / rel
        if not path.is_file():
            print(f"manifest parity: FAIL missing {rel}", file=sys.stderr)
            return 1
        records[label] = record_of(json.loads(path.read_text(encoding="utf-8")), container)

    failures = 0
    for field in SHARED_FIELDS:
        present = {label: rec[field] for label, rec in records.items() if field in rec}
        if not present:
            if field in MUST_BE_SHARED:
                print(f"FAIL  `{field}` appears in no manifest at all", file=sys.stderr)
                failures += 1
            continue
        if field in MUST_BE_SHARED and len(present) < 2:
            print(
                f"FAIL  `{field}` appears in only {list(present)} — nothing left to agree with",
                file=sys.stderr,
            )
            failures += 1
            continue
        distinct = {json.dumps(v, sort_keys=True) for v in present.values()}
        if len(distinct) > 1:
            failures += 1
            print(f"FAIL  `{field}` differs across manifests:", file=sys.stderr)
            for label, value in sorted(present.items()):
                shown = value if len(str(value)) <= 90 else f"{str(value)[:87]}..."
                print(f"        {label:22} {shown!r}", file=sys.stderr)
        else:
            print(f"ok    `{field}` agrees across {len(present)} manifest(s)")

    print(f"manifest parity: {len(records)} manifests, {failures} field(s) disagreeing")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())

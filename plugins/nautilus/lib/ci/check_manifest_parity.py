#!/usr/bin/env python3
"""Fail if the four host manifests disagree about the same plugin.

One skills tree is registered with four hosts through four manifests:

    .claude-plugin/marketplace.json            Claude Code marketplace
    .agents/plugins/marketplace.json           Codex / OpenHands registration
    plugins/nautilus/.claude-plugin/plugin.json    Claude Code
    plugins/nautilus/.codex-plugin/plugin.json     Codex

They describe one thing, so the fields they share must agree. Nothing checked
that. `validate_manifests.sh` runs `claude plugin validate --strict`, which
knows only about the two Claude files and validates each in isolation -- it
cannot see that the Codex manifest says something different, because it never
opens it.

The failure this catches is a one-sided edit: someone improves the description
in `plugin.json`, the marketplace keeps the old one, and from then on the same
plugin introduces itself differently depending on which CLI loaded it. Nothing
errors. The only symptom is a model that behaves differently across hosts for a
reason nobody can see, which is the hardest class of bug this repo has.

Parity is declared here as an explicit table rather than inferred from whatever
happens to match today, so a field that is *supposed* to differ (Codex's
`interface` block, the marketplace's `source`) is silent by construction, and a
field that stops appearing anywhere fails loudly instead of quietly passing.

Exit status: 0 when every shared field agrees, 1 otherwise.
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
    """The plugin's own record, with a marketplace's outer wrapper merged in.

    `displayName` sits on the marketplace entry in one file and on the outer
    `interface` block in another; both describe the same plugin, so both are
    folded in before comparison. The inner record wins on a conflict.
    """
    outer: dict[str, Any] = {}
    if isinstance(doc.get("interface"), dict):
        outer.update(doc["interface"])
    if container is None:
        merged = {**outer, **doc}
        if isinstance(doc.get("interface"), dict):
            merged.update({k: v for k, v in doc["interface"].items() if k not in doc})
        return merged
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

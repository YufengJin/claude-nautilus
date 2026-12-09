#!/usr/bin/env python3
"""Hold the benchmark registry to what it claims.

Two failure modes matter here and neither shows up in any other gate.

The first is a claim with nothing behind it: an entry marked `verified` with no
image digest, or one that names a spec file that is not there. The registry's
only value is that an agent can act on it without checking, so a claim it cannot
honour is worse than a missing entry -- the agent spends a turn discovering the
gap and has no way to tell a gap from a bug.

The second is silence. An entry with no spec is fine; an entry with no spec and
no stated reason is not, because `{"found": false}` reads identically to a
broken tool. Every negative in this registry has to be a sentence.

Parsing and lookups come from `mcp/nautilus/registry.py`, spec checks from the
spec schema and validate_spec.py, so this file adds only the rules those cannot
state.

    validate_registry.py [--plugin-root DIR] [--benchmarks FILE] [--quiet]

`--benchmarks` checks FILE in place of the root's data file, so a writer's
`--dry-run` output can be held to the same rules before anything is written.

Exit 0 when every claim is backed, 1 otherwise. Warnings never fail: a spec that
honestly records an inference is doing the right thing, and CI printing it is
the point.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import re
import sys
from pathlib import Path
from typing import Any

PLUGIN_ROOT = Path(__file__).resolve().parents[2]

#: A reason shorter than this is not a reason. The bar is deliberately low --
#: it exists to catch `spec_absent_reason: "n/a"`, not to mandate an essay.
MIN_REASON_CHARS = 60

DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
IMAGE_ID_RE = re.compile(r"^[0-9a-f]{12}$")
COMMIT_RE = re.compile(r"^[0-9a-f]{7,40}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
NAME_RE = re.compile(r"^[a-z][a-z0-9_-]*$")
#: An unquoted YAML date becomes a `datetime.date`, which a plain json.dumps of
#: the entry then refuses to serialise. The loader coerces it, but the file is
#: what people edit, so the file is what gets checked.
UNQUOTED_DATE_LINE = re.compile(r"^\s+\w*_at:\s*\d{4}-\d{2}-\d{2}")


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:  # pragma: no cover
        raise RuntimeError(f"cannot import {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class Report:
    def __init__(self, quiet: bool = False) -> None:
        self.errors: list[str] = []
        self.warnings: list[str] = []
        self.quiet = quiet

    def error(self, where: str, message: str) -> None:
        self.errors.append(f"{where}: {message}")

    def warn(self, where: str, message: str) -> None:
        self.warnings.append(f"{where}: {message}")

    def note(self, line: str) -> None:
        if not self.quiet:
            print(line)


# --------------------------------------------------------------------- entries

def check_entry(entry: dict, report: Report) -> None:
    name = entry.get("name")
    where = f"benchmarks.yaml[{name or '?'}]"

    if not isinstance(name, str) or not NAME_RE.match(name):
        report.error(where, "name must be lowercase alphanumeric with - or _")
        return

    for field in ("status", "category", "github", "branch", "commit", "user_id"):
        if not entry.get(field):
            report.error(where, f"missing {field}")
        elif not isinstance(entry[field], str):
            report.error(where, f"{field} {entry[field]!r} is not a string; quote it in the file")
    if "spec" not in entry:
        report.error(where, "missing spec (use `spec: null` plus spec_absent_reason if there is none)")

    status, category = entry.get("status"), entry.get("category")
    if status not in ("verified", "unverified"):
        report.error(where, f"status {status!r} is not verified or unverified")
    if category not in ("il", "rl", "mixed"):
        report.error(where, f"category {category!r} is not il, rl or mixed")

    github = str(entry.get("github") or "")
    if github and not github.startswith(("https://", "git@")):
        report.error(where, f"github {github!r} is not a clonable URL")
    commit = str(entry.get("commit") or "")
    if commit and not COMMIT_RE.match(commit):
        report.error(where, f"commit {commit!r} is not a hex SHA")

    if entry.get("image_pullable") is False and not entry.get("pullability_checked_at"):
        report.error(where, "image_pullable is false with no pullability_checked_at")
    for field in ("submitted_at", "verified_at", "pullability_checked_at"):
        value = entry.get(field)
        if value and not DATE_RE.match(str(value)):
            report.error(where, f"{field} {value!r} is not YYYY-MM-DD")

    if status == "verified":
        for field in ("image", "image_id", "image_digest", "size", "verified_at"):
            if not entry.get(field):
                report.error(where, f"claims verified but has no {field}")
        digest = str(entry.get("image_digest") or "")
        if digest and not DIGEST_RE.match(digest):
            report.error(where, f"image_digest {digest!r} is not sha256:<64 hex>")
        image_id = str(entry.get("image_id") or "")
        if image_id and not IMAGE_ID_RE.match(image_id):
            report.error(where, f"image_id {image_id!r} is not a 12-character short id")
    else:
        if entry.get("verified_at"):
            report.error(where, "is unverified but carries a verified_at date")

    if not entry.get("spec"):
        reason = str(entry.get("spec_absent_reason") or "").strip()
        if len(reason) < MIN_REASON_CHARS:
            report.error(
                where,
                "ships no spec and gives no usable reason. get_benchmark_spec returns this "
                "text verbatim; make it something the reader can act on.",
            )
    elif entry.get("spec_absent_reason"):
        report.error(where, "has both a spec and a spec_absent_reason")


# ----------------------------------------------------------------------- specs

def check_spec(entry: dict, spec_dir: Path, schema: dict, validate_spec: Any, report: Report) -> None:
    stem = entry.get("spec")
    if not stem:
        return
    name = entry["name"]
    path = spec_dir / f"{stem}.json"
    where = f"specs/benchmarks/{stem}.json"

    if not path.exists():
        report.error(f"benchmarks.yaml[{name}]", f"declares spec {stem!r} but {where} does not exist")
        return
    try:
        spec = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        report.error(where, f"is not valid JSON: {exc}")
        return

    if spec.get("benchmark_name") != name:
        report.error(where, f"benchmark_name is {spec.get('benchmark_name')!r}, entry is {name!r}")

    # Structure, vocabularies and the cross-field checks JSON Schema cannot
    # express, all driven by the same schema and the same code the skills use.
    sub = validate_spec.validate(spec, schema)
    report.errors.extend(f"{where} {e}" for e in sub.errors)
    report.warnings.extend(f"{where} {w}" for w in sub.warnings)

    # Registry-only rule. A skill that just captured a spec was present at the
    # capture; a reader of this registry was not, and has no other way to ask
    # how much of it was measured.
    prov = spec.get("provenance")
    if not isinstance(prov, dict):
        report.error(where, "registry specs must carry a provenance block")
        return
    if prov.get("method") != "captured":
        report.warn(where, f"provenance.method is {prov.get('method')!r}, not a fresh capture")
    for item in prov.get("derived") or []:
        report.warn(where, f"derived: {item.get('field')} -- {item.get('rule', '')[:90]}")


# ------------------------------------------------------------------------ main

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--plugin-root", type=Path, default=PLUGIN_ROOT)
    parser.add_argument("--benchmarks", type=Path, default=None)
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)

    root = args.plugin_root.resolve()
    report = Report(args.quiet)

    registry = _load_module("nautilus_registry", root / "mcp" / "nautilus" / "registry.py")
    validate_spec = _load_module(
        "nautilus_validate_spec",
        root / "skills" / "package-benchmark" / "scripts" / "validate_spec.py",
    )

    data_path = args.benchmarks or root / "mcp" / "nautilus" / "data" / "benchmarks.yaml"
    registry.BENCH_YAML = data_path
    spec_dir = root / "mcp" / "nautilus" / "specs" / "benchmarks"
    schema = json.loads((spec_dir / "_schema.json").read_text(encoding="utf-8"))

    try:
        entries = registry.load_benchmarks(data_path)
    except registry.RegistryError as exc:
        print(f"FAIL {exc}", file=sys.stderr)
        return 1

    for line in data_path.read_text(encoding="utf-8").splitlines():
        if UNQUOTED_DATE_LINE.match(line):
            report.error("benchmarks.yaml", f"unquoted date will parse as a datetime.date: {line.strip()}")

    if not entries:
        report.error("benchmarks.yaml", "holds no entries")

    seen: set[str] = set()
    for entry in entries:
        name = entry.get("name")
        if name in seen:
            report.error("benchmarks.yaml", f"duplicate entry {name!r}")
        seen.add(name)
        check_entry(entry, report)
        check_spec(entry, spec_dir, schema, validate_spec, report)

    declared = {e["spec"] for e in entries if e.get("spec")}
    for path in sorted(spec_dir.glob("*.json")):
        if path.name == "_schema.json" or path.is_symlink():
            continue
        if path.stem not in declared:
            report.error(
                f"specs/benchmarks/{path.name}",
                "is not referenced by any entry. get_benchmark_spec reaches specs only "
                "through the registry, so this file is unreachable.",
            )

    # Every lookup path the tools expose, exercised against the real data. A
    # registry that parses but cannot be queried has failed at its only job.
    for entry in entries:
        name = entry["name"]
        hit = registry.lookup_benchmark(name)
        if not hit.get("found"):
            report.error("lookup_benchmark", f"cannot find {name!r} by its own name")
        by_url = registry.lookup_benchmark(str(entry.get("github", "")))
        if by_url.get("found") and by_url["benchmark"]["name"] != name:
            report.error("lookup_benchmark", f"{entry.get('github')} resolves to {by_url['benchmark']['name']!r}")
        answer = registry.get_benchmark_spec(name)
        if bool(entry.get("spec")) != bool(answer.get("found")):
            report.error("get_benchmark_spec", f"{name!r} disagrees with its own entry")
        if not answer.get("found") and not answer.get("reason"):
            report.error("get_benchmark_spec", f"{name!r} returns a negative with no reason")
        json.dumps(entry)  # raises TypeError if a scalar survived as a date

    report.note("")
    report.note(f"{'entry':<16}{'status':<12}{'category':<10}{'spec':<12}provenance")
    report.note("-" * 72)
    for entry in entries:
        stem = entry.get("spec")
        prov = "-"
        if stem:
            spec_path = spec_dir / f"{stem}.json"
            if spec_path.exists():
                spec = json.loads(spec_path.read_text(encoding="utf-8"))
                method = (spec.get("provenance") or {}).get("method", "?")
                prov = f"{method}, cross-task check {validate_spec.validate(spec, schema).cross_task}"
        report.note(
            f"{entry.get('name', '?'):<16}{entry.get('status', '?'):<12}"
            f"{entry.get('category', '?'):<10}{str(stem or 'none'):<12}{prov}"
        )
    report.note("")

    for warning in report.warnings:
        print(f"warn {warning}")
    for error in report.errors:
        print(f"FAIL {error}", file=sys.stderr)

    if report.errors:
        print(f"\n{len(report.errors)} unbacked claim(s) in the registry", file=sys.stderr)
        return 1
    print(f"registry ok: {len(entries)} entries, {len(declared)} spec(s), {len(report.warnings)} warning(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

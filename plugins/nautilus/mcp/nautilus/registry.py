#!/usr/bin/env python3
"""Read the nautilus benchmark registry. No MCP, no network, no writes.

`server.py` is a thin MCP wrapper over this module. The split exists because the
registry has to be readable in three situations where an MCP client is not
available: the CI gate (`lib/ci/validate_registry.py`), a host that cannot be
given an MCP server at all, and a maintainer at a shell. Anything that has to
agree about what the registry says imports this file rather than parsing YAML on
its own -- one parser means one answer.

As a command line:

    registry.py list [--status verified|unverified|any] [--category il|rl|mixed]
    registry.py lookup <name-or-github-url>
    registry.py spec <name>
    registry.py paths

Exit status 0 when the query succeeded, 1 when nothing matched, 2 on a broken
registry. `--json` prints the same structure the MCP tools return.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
SPECS_DIR = ROOT / "specs"
BENCH_YAML = DATA_DIR / "benchmarks.yaml"
BENCH_SPECS = SPECS_DIR / "benchmarks"

#: Vocabularies the data file is held to. `validate_registry.py` imports these
#: rather than restating them.
STATUSES = ("verified", "unverified")
CATEGORIES = ("il", "rl", "mixed")
REQUIRED_FIELDS = (
    "name",
    "status",
    "category",
    "github",
    "branch",
    "commit",
    "user_id",
    "spec",
)
#: Fields an entry must carry once it claims `status: verified`. An unverified
#: entry has no image yet, which is the whole meaning of the word.
VERIFIED_FIELDS = ("image", "image_id", "image_digest", "size", "verified_at")
#: Optional, but the difference between a usable entry and a dead end on a fresh
#: host: `image_pullable` (anonymous `docker manifest inspect` succeeds),
#: `pullability_checked_at`, and for an unpullable image a `build` block
#: {context, dockerfile, command, verified_at, notes} recording how it was
#: rebuilt from this entry's own branch/commit pin.
OPTIONAL_DISTRIBUTION_FIELDS = ("image_pullable", "pullability_checked_at", "build")

TABLE_HEADERS = (
    "name",
    "user_id",
    "image",
    "image_pullable",
    "category",
    "status",
    "spec",
    "verified_at",
    "github",
)


class RegistryError(RuntimeError):
    """The registry file is missing, unparseable, or not shaped like a registry."""


# ---------------------------------------------------------------- yaml loading

def _yaml_load(text: str) -> Any:
    """Parse YAML, or explain precisely what is missing.

    There is deliberately no hand-rolled fallback parser. The previous one
    returned dates as strings while PyYAML returned `datetime.date`, so the
    registry answered differently depending on which packages happened to be
    installed -- a difference nothing in the test suite could see.
    """
    try:
        import yaml
    except ImportError as exc:  # pragma: no cover - environment-dependent
        raise RegistryError(
            "PyYAML is required to read the registry. Install it "
            "(`pip install pyyaml`) or run the server through `uv run`, which "
            "reads the dependency list out of server.py."
        ) from exc
    try:
        return yaml.safe_load(text)
    except Exception as exc:  # yaml.YAMLError and friends
        raise RegistryError(f"{BENCH_YAML} is not valid YAML: {exc}") from exc


def _jsonable(value: Any) -> Any:
    """Coerce a parsed YAML value into something json.dumps accepts.

    Unquoted `2026-05-03` is a `datetime.date` to PyYAML, and a bare
    `json.dumps` of an entry containing one raises `TypeError`. The data file
    quotes its dates so this never fires there; the coercion stays because the
    next person to hand-edit the file will not know that, and a registry that
    breaks the caller's serializer is worse than one that returns a string.
    """
    if isinstance(value, (_dt.date, _dt.datetime)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    return value


def load_benchmarks(path: Path | None = None) -> list[dict]:
    """Every registry entry, in file order, with JSON-safe scalars."""
    path = path or BENCH_YAML
    if not path.exists():
        raise RegistryError(f"registry data file not found: {path}")
    data = _yaml_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise RegistryError(f"{path}: top level is not a mapping")
    items = data.get("benchmarks")
    if items is None:
        raise RegistryError(f"{path}: no `benchmarks:` key")
    if not isinstance(items, list):
        raise RegistryError(f"{path}: `benchmarks:` is not a list")
    return [_jsonable(item) for item in items]


# --------------------------------------------------------------- fuzzy matching

def url_basename(s: str) -> str:
    """Repo basename from a git URL.

    'https://github.com/foo/bar.git' and 'git@github.com:foo/bar.git' both give
    'bar'; a bare 'bar' gives itself.
    """
    s = s.strip().rstrip("/")
    last = re.split(r"[/:]", s)[-1]
    if last.endswith(".git"):
        last = last[:-4]
    return last


def normalize(s: str) -> str:
    """Lowercase, drop a trailing version number, drop punctuation.

    'ManiSkill3' and 'mani-skill' both become 'maniskill'. This is what lets a
    fork URL find the entry the fork was made from.
    """
    s = s.lower()
    s = re.sub(r"\d+$", "", s)
    return re.sub(r"[^a-z0-9]", "", s)


def match_entry(entry: dict, query: str) -> str | None:
    """Match type, highest confidence first, or None.

    Returns 'exact_name' | 'exact_url' | 'fuzzy_basename' | 'fuzzy_normalized'.
    """
    name = entry.get("name") or ""
    github = entry.get("github") or ""

    if name and name == query:
        return "exact_name"
    if github and github == query:
        return "exact_url"

    basename = url_basename(query)
    if basename and name and basename.lower() == name.lower():
        return "fuzzy_basename"

    nn = normalize(name)
    if nn and (normalize(query) == nn or (basename and normalize(basename) == nn)):
        return "fuzzy_normalized"
    return None


# ------------------------------------------------------------------- rendering

def format_table(headers: list[str], rows: list[list[Any]]) -> str:
    if not rows:
        return "(empty)"
    cells = [[("" if c is None else str(c)) for c in row] for row in rows]
    widths = [len(h) for h in headers]
    for row in cells:
        for i, cell in enumerate(row):
            widths[i] = max(widths[i], len(cell))
    fmt = "  ".join(f"{{:<{w}}}" for w in widths)
    out = [fmt.format(*headers), fmt.format(*("-" * w for w in widths))]
    out.extend(fmt.format(*row) for row in cells)
    return "\n".join(out)


# ----------------------------------------------------------------- the queries

def list_benchmarks(status: str | None = "verified", category: str | None = None) -> dict:
    items = load_benchmarks()
    cat = category.lower() if category else None
    keep = [
        b
        for b in items
        if (status is None or b.get("status") == status)
        and (cat is None or str(b.get("category") or "").lower() == cat)
    ]
    headers = list(TABLE_HEADERS)
    rows = [[b.get(h, "") for h in headers] for b in keep]
    return {"count": len(keep), "benchmarks": keep, "formatted_table": format_table(headers, rows)}


def _pullability_hint(entry: dict) -> str | None:
    """What to do when this entry's image cannot be pulled.

    `image_pullable: false` means the published image sits in a private
    namespace: a host without credentials for it gets `denied: requested access
    to the resource is denied`, which reads like the benchmark is unsupported
    when in fact only the *distribution* is. The entry still pins a branch and a
    commit, and that pin is the answer -- rebuilding from it keeps the packaged
    contract (eval entry point, spec, wire-protocol wheel), whereas going back to
    the upstream project re-packages a different tree.
    """
    if entry.get("image_pullable") is not False:
        return None
    build = entry.get("build") or {}
    cmd = build.get("command")
    where = f"{entry.get('github')} @ {entry.get('branch')} ({entry.get('commit')})"
    tail = (
        f" Verified build: clone {where}, then `{cmd}`."
        if cmd
        else f" No build recipe recorded yet: clone {where} and look for its own Dockerfile."
    )
    return (
        f"{entry['image']} is not anonymously pullable"
        f" (checked {entry.get('pullability_checked_at', 'undated')})."
        " Rebuild from this entry's pin rather than re-packaging upstream; the rebuild"
        " has its own digest, so image_digest above no longer describes it." + tail
    )


def lookup_benchmark(name_or_url: str) -> dict:
    for entry in load_benchmarks():
        mt = match_entry(entry, name_or_url)
        if mt:
            result = {"found": True, "benchmark": entry, "match_type": mt}
            hint = _pullability_hint(entry)
            if hint:
                result["image_hint"] = hint
            return result
    return {
        "found": False,
        "reason": (
            f"no registry entry matches {name_or_url!r} by name, GitHub URL, URL "
            "basename or normalised name. The benchmark may still be perfectly "
            "usable -- it just has no published image here."
        ),
    }


def get_benchmark_spec(name: str) -> dict:
    """The observation/action spec for a registered benchmark.

    Every negative answer says why. A bare `{"found": false}` is indistinguishable
    from a broken tool, and an agent that receives one has no way to tell "this
    benchmark is unknown" from "this benchmark is known and deliberately ships no
    spec" -- the second is a fact worth acting on.
    """
    safe = Path(name).name
    if safe != name or not safe or safe.startswith("."):
        return {
            "found": False,
            "reason": f"{name!r} is not a benchmark name. Pass the `name` field of a registry entry.",
        }

    entry = next((b for b in load_benchmarks() if b.get("name") == safe), None)
    if entry is None:
        return {
            "found": False,
            "reason": f"{safe!r} is not in the registry; call lookup_benchmark first.",
        }

    stem = entry.get("spec")
    if not stem:
        return {
            "found": False,
            "registered": True,
            "reason": entry.get("spec_absent_reason")
            or f"{safe!r} is registered but ships no observation/action spec.",
        }

    path = BENCH_SPECS / f"{Path(str(stem)).name}.json"
    if not path.exists():
        return {
            "found": False,
            "registered": True,
            "reason": (
                f"{safe!r} declares spec {stem!r} but {path.name} is missing from the "
                "registry. This is a packaging bug -- report it rather than working around it."
            ),
        }
    try:
        spec = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return {"found": False, "registered": True, "reason": f"{path.name} is not valid JSON: {exc}"}
    return {"found": True, "spec": spec}


# ------------------------------------------------------------------------ CLI

def _main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--json", action="store_true", help="print the structure the MCP tools return")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_list = sub.add_parser("list", help="list registry entries")
    p_list.add_argument("--status", default="verified", choices=[*STATUSES, "any"])
    p_list.add_argument("--category", default=None, choices=list(CATEGORIES))

    p_lookup = sub.add_parser("lookup", help="find one entry by name or GitHub URL")
    p_lookup.add_argument("query")

    p_spec = sub.add_parser("spec", help="print a benchmark's observation/action spec")
    p_spec.add_argument("name")

    sub.add_parser("paths", help="print the resolved data and spec locations")

    args = parser.parse_args(argv)

    try:
        if args.cmd == "list":
            result = list_benchmarks(None if args.status == "any" else args.status, args.category)
            print(json.dumps(result, indent=2) if args.json else result["formatted_table"])
            return 0 if result["count"] else 1
        if args.cmd == "lookup":
            result = lookup_benchmark(args.query)
            if args.json:
                print(json.dumps(result, indent=2))
            elif result["found"]:
                b = result["benchmark"]
                print(f"{b['name']}  ({result['match_type']})")
                for key in TABLE_HEADERS[1:]:
                    print(f"  {key}: {b.get(key, '')}")
                if not b.get("spec"):
                    print(f"  spec_absent_reason: {b.get('spec_absent_reason', '')}")
            else:
                print(result["reason"], file=sys.stderr)
            return 0 if result["found"] else 1
        if args.cmd == "spec":
            result = get_benchmark_spec(args.name)
            if result["found"]:
                print(json.dumps(result if args.json else result["spec"], indent=2))
                return 0
            print(json.dumps(result, indent=2) if args.json else result["reason"], file=sys.stderr)
            return 1
        if args.cmd == "paths":
            for label, path in (("data", BENCH_YAML), ("specs", BENCH_SPECS)):
                print(f"{label}: {path}{'' if path.exists() else '   (MISSING)'}")
            return 0
    except RegistryError as exc:
        print(f"registry error: {exc}", file=sys.stderr)
        return 2
    return 2  # pragma: no cover - argparse rejects anything else


if __name__ == "__main__":
    raise SystemExit(_main())

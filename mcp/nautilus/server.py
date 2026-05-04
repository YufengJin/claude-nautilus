#!/usr/bin/env python3
"""nautilus — read-only MCP server for the benchmark / policy registry.

Single source of truth for two registries:
  - data/benchmarks.yaml: verified benchmark docker images (maintainer-curated)
  - data/policies.yaml:   verified policy server docker images (maintainer-curated)
And per-item specs:
  - specs/benchmarks/<name>.json: obs/action layout
  - specs/policies/<name>.json:   model spec

The registry is **read-only** at runtime. Adding a new verified entry is a
maintainer-only flow: hand-edit the YAML and drop a spec JSON in this plugin
repo, then `git commit` + plugin release. Agents (env-generator /
benchmark-generator / policy-generator) only produce repo-local
artifacts (e.g. `<repo>/.nautilus/policy-spec.json`); they cannot mutate
this registry. See README.md "How to graduate to verified" for the curation
flow.

Tools (all return JSON, never multi-page text; the only long-text field allowed
is `formatted_table`, used by thin slash skills `/benchmark` and `/policy`).
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

ROOT = Path(__file__).parent
DATA_DIR = ROOT / "data"
SPECS_DIR = ROOT / "specs"
BENCH_YAML = DATA_DIR / "benchmarks.yaml"
POLICY_YAML = DATA_DIR / "policies.yaml"

mcp = FastMCP("nautilus-registry")


# ---------- yaml shim (PyYAML if present, otherwise minimal parser) ----------

try:
    import yaml as _yaml

    def yaml_load(text: str) -> dict:
        return _yaml.safe_load(text) or {}
except ImportError:  # fallback for environments without PyYAML
    def yaml_load(text: str) -> dict:
        result: dict = {"schema_version": 1}
        items: list[dict] = []
        list_key: str | None = None
        current: dict | None = None
        for raw in text.splitlines():
            line = raw.rstrip()
            if not line or line.lstrip().startswith("#"):
                continue
            stripped = line.lstrip()
            indent = len(line) - len(stripped)
            if indent == 0 and stripped.endswith(":"):
                key = stripped[:-1].strip()
                if key in ("benchmarks", "policies"):
                    list_key = key
                    items = []
                    result[key] = items
                continue
            if indent == 0 and ":" in stripped:
                k, _, v = stripped.partition(":")
                result[k.strip()] = _coerce(v.strip())
                continue
            if list_key and stripped.startswith("- "):
                current = {}
                items.append(current)
                stripped = stripped[2:]
                if ":" in stripped:
                    k, _, v = stripped.partition(":")
                    current[k.strip()] = _coerce(v.strip())
            elif current is not None and ":" in stripped:
                k, _, v = stripped.partition(":")
                current[k.strip()] = _coerce(v.strip())
        return result

    def _coerce(v: str) -> Any:
        v = v.strip()
        if v.startswith('"') and v.endswith('"'):
            return v[1:-1]
        if v.startswith("[") and v.endswith("]"):
            inner = v[1:-1].strip()
            if not inner:
                return []
            return [_coerce(x.strip()) for x in inner.split(",")]
        if v in ("true", "True"):
            return True
        if v in ("false", "False"):
            return False
        return v


# ---------- registry I/O (read-only) ----------

def _load(path: Path, list_key: str) -> tuple[dict, list[dict]]:
    if not path.exists():
        return {"schema_version": 1, list_key: []}, []
    data = yaml_load(path.read_text())
    items = data.get(list_key) or []
    return data, items


def _format_table(headers: list[str], rows: list[list[str]]) -> str:
    if not rows:
        return "(empty)"
    widths = [len(h) for h in headers]
    for row in rows:
        for i, cell in enumerate(row):
            widths[i] = max(widths[i], len(str(cell)))
    fmt = "  ".join(f"{{:<{w}}}" for w in widths)
    out = [fmt.format(*headers), fmt.format(*("-" * w for w in widths))]
    for row in rows:
        out.append(fmt.format(*[str(c) for c in row]))
    return "\n".join(out)


# ---------- fuzzy match helpers (shared by benchmark + policy lookup) ----------

def _url_basename(s: str) -> str:
    """Extract repo basename from a github URL.

    'https://github.com/foo/bar.git'  → 'bar'
    'git@github.com:foo/bar.git'      → 'bar'
    'github.com/foo/bar'              → 'bar'
    'bar' (no slashes)                → 'bar'
    """
    s = s.strip().rstrip("/")
    # split on either '/' or ':' (to handle git@host:user/repo form)
    last = re.split(r"[/:]", s)[-1]
    if last.endswith(".git"):
        last = last[:-4]
    return last


def _normalize(s: str) -> str:
    """Aggressive normalization for fuzzy match.

    - lowercase
    - strip trailing digits ('ManiSkill3' → 'maniskill')
    - drop non-alphanumeric ('mani-skill' → 'maniskill')
    """
    s = s.lower()
    s = re.sub(r"\d+$", "", s)
    s = re.sub(r"[^a-z0-9]", "", s)
    return s


def _match_entry(entry: dict, query: str) -> str | None:
    """Try to match a registry entry against a query string.

    Returns one of: 'exact_name' | 'exact_url' | 'fuzzy_basename' | 'fuzzy_normalized' | None.
    Match types are listed in priority order (highest first).
    """
    name = entry.get("name", "") or ""
    github = entry.get("github", "") or ""

    # 1. exact name
    if name and name == query:
        return "exact_name"
    # 2. exact github URL
    if github and github == query:
        return "exact_url"

    basename = _url_basename(query)

    # 3. URL basename matches entry name (case-insensitive, .git stripped)
    if basename and name and basename.lower() == name.lower():
        return "fuzzy_basename"

    # 4. aggressive normalization on both sides — covers 'ManiSkill3' ≈ 'maniskill'
    nq = _normalize(query)
    nb = _normalize(basename) if basename else ""
    nn = _normalize(name)
    if nn and (nq == nn or nb == nn):
        return "fuzzy_normalized"

    return None


# ---------- benchmark tools (read-only) ----------

@mcp.tool()
def list_benchmarks(status: str | None = "verified", category: str | None = None) -> dict:
    """List benchmarks. Defaults to status=verified. Pass status=null to list all."""
    _, items = _load(BENCH_YAML, "benchmarks")
    cat_norm = category.lower() if category else None
    filtered = [
        b for b in items
        if (status is None or b.get("status") == status)
        and (cat_norm is None or (b.get("category") or "").lower() == cat_norm)
    ]
    headers = ["name", "user_id", "image", "category", "status", "verified_at", "github"]
    rows = [[b.get(h, "") for h in headers] for b in filtered]
    return {
        "count": len(filtered),
        "benchmarks": filtered,
        "formatted_table": _format_table(headers, rows),
    }


@mcp.tool()
def lookup_benchmark(name_or_url: str) -> dict:
    """Look up one benchmark by name OR github URL (fork-tolerant, case-insensitive).

    Match priority (returns first hit):
      1. exact name           — `name_or_url == entry.name`
      2. exact github URL     — `name_or_url == entry.github`
      3. fuzzy URL basename   — `<repo>` from URL ≈ entry.name (case-insensitive)
      4. fuzzy normalized     — lowercased + trailing-digits-stripped + alnum-only

    Use case for fuzzy: a fork like `https://github.com/zhuoqun-chen/ManiSkill3`
    matches verified `maniskill` via 'ManiSkill3' → 'maniskill' normalization.

    Returns `{found, benchmark?, match_type?}` where `match_type` is one of
    `exact_name | exact_url | fuzzy_basename | fuzzy_normalized`.
    """
    _, items = _load(BENCH_YAML, "benchmarks")
    for b in items:
        mt = _match_entry(b, name_or_url)
        if mt:
            return {"found": True, "benchmark": b, "match_type": mt}
    return {"found": False}


@mcp.tool()
def get_benchmark_spec(name: str) -> dict:
    """Read benchmark obs/action spec. Returns {found, spec?}."""
    path = SPECS_DIR / "benchmarks" / f"{name}.json"
    if not path.exists():
        return {"found": False}
    return {"found": True, "spec": json.loads(path.read_text())}


# ---------- policy tools (read-only) ----------

@mcp.tool()
def list_policies(status: str | None = "verified", compatible_benchmark: str | None = None) -> dict:
    """List policies. Defaults to status=verified. Pass compatible_benchmark to filter."""
    _, items = _load(POLICY_YAML, "policies")
    filtered = [
        p for p in items
        if (status is None or p.get("status") == status)
        and (compatible_benchmark is None or compatible_benchmark in (p.get("compatible_benchmarks") or []))
    ]
    headers = ["name", "user_id", "image", "compatible_benchmarks", "status", "verified_at", "github"]
    rows = []
    for p in filtered:
        row = [p.get(h, "") for h in headers]
        cb_idx = headers.index("compatible_benchmarks")
        if isinstance(row[cb_idx], list):
            row[cb_idx] = ",".join(row[cb_idx])
        rows.append(row)
    return {
        "count": len(filtered),
        "policies": filtered,
        "formatted_table": _format_table(headers, rows),
    }


@mcp.tool()
def lookup_policy(name_or_url: str) -> dict:
    """Look up one policy by name OR github URL (fork-tolerant, case-insensitive).

    Match priority (returns first hit):
      1. exact name           — `name_or_url == entry.name`
      2. exact github URL     — `name_or_url == entry.github`
      3. fuzzy URL basename   — `<repo>` from URL ≈ entry.name (case-insensitive)
      4. fuzzy normalized     — lowercased + trailing-digits-stripped + alnum-only

    Symmetric to `lookup_benchmark` so fork URLs of verified policies still hit.

    Returns `{found, policy?, match_type?}` where `match_type` is one of
    `exact_name | exact_url | fuzzy_basename | fuzzy_normalized`.
    """
    _, items = _load(POLICY_YAML, "policies")
    for p in items:
        mt = _match_entry(p, name_or_url)
        if mt:
            return {"found": True, "policy": p, "match_type": mt}
    return {"found": False}


@mcp.tool()
def get_policy_spec(name: str) -> dict:
    """Read policy spec. Returns {found, spec?}."""
    path = SPECS_DIR / "policies" / f"{name}.json"
    if not path.exists():
        return {"found": False}
    return {"found": True, "spec": json.loads(path.read_text())}


if __name__ == "__main__":
    mcp.run()

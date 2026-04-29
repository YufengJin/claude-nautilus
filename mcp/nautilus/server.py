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


# ---------- benchmark tools (read-only) ----------

@mcp.tool()
def list_benchmarks(status: str | None = "verified", category: str | None = None) -> dict:
    """List benchmarks. Defaults to status=verified. Pass status=null to list all."""
    _, items = _load(BENCH_YAML, "benchmarks")
    filtered = [
        b for b in items
        if (status is None or b.get("status") == status)
        and (category is None or b.get("category") == category)
    ]
    headers = ["name", "user_id", "image", "category", "status", "verified_at", "github"]
    rows = [[b.get(h, "") for h in headers] for b in filtered]
    return {
        "count": len(filtered),
        "benchmarks": filtered,
        "formatted_table": _format_table(headers, rows),
    }


@mcp.tool()
def lookup_benchmark(name: str) -> dict:
    """Look up one benchmark by name. Returns {found, benchmark?}."""
    _, items = _load(BENCH_YAML, "benchmarks")
    for b in items:
        if b.get("name") == name:
            return {"found": True, "benchmark": b}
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
    """Look up policy by name OR github url. Returns {found, policy?}."""
    _, items = _load(POLICY_YAML, "policies")
    for p in items:
        if p.get("name") == name_or_url or p.get("github") == name_or_url:
            return {"found": True, "policy": p}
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

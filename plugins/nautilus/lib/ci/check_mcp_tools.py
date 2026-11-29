#!/usr/bin/env python3
"""Fail if the registry MCP server stops exposing exactly its three tools.

The registry is reachable only through this server, so its tool surface is an
interface: a renamed or dropped tool breaks every skill that queries it, at
model-call time, where it looks like the model failing to find a benchmark.

* the tool names are exactly the expected set;
* every tool has a description (the model selects on it);
* `list_benchmarks()` is non-empty (an empty registry answers every query).

Uses the public async `list_tools()`, not FastMCP internals. Needs `mcp[cli]`
pinned `<2` (see pyproject.toml): FastMCP left the SDK at 2.0.
"""

from __future__ import annotations

import argparse
import asyncio
import importlib.util
import sys
from pathlib import Path

# lib/ci/check_mcp_tools.py -> lib/ci -> lib -> the plugin root.
PLUGIN_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SERVER = PLUGIN_ROOT / "mcp" / "nautilus" / "server.py"

EXPECTED_TOOLS = {"list_benchmarks", "lookup_benchmark", "get_benchmark_spec"}


def load_server(path: Path):
    spec = importlib.util.spec_from_file_location("nautilus_mcp_server", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("server", nargs="?", default=DEFAULT_SERVER, type=Path)
    args = ap.parse_args(argv)
    server_path = Path(args.server)

    if not server_path.is_file():
        print(f"mcp tools: FAIL no server at {server_path}", file=sys.stderr)
        return 1

    module = load_server(server_path)
    tools = asyncio.run(module.mcp.list_tools())
    got = {t.name for t in tools}

    failures: list[str] = []
    if got != EXPECTED_TOOLS:
        missing = sorted(EXPECTED_TOOLS - got)
        extra = sorted(got - EXPECTED_TOOLS)
        detail = ", ".join(
            p for p in (f"missing {missing}" if missing else "", f"unexpected {extra}" if extra else "") if p
        )
        failures.append(f"tool surface drifted: {detail}")

    for tool in tools:
        if not (tool.description or "").strip():
            failures.append(f"{tool.name} has no description — the model selects on it")

    count = module.list_benchmarks().get("count", 0)
    if not count:
        failures.append("registry answers with zero benchmarks — every lookup succeeds and finds nothing")

    for f in failures:
        print(f"FAIL  {f}", file=sys.stderr)
    if not failures:
        print(f"mcp tools: ok {len(got)} tools, descriptions present, {count} benchmarks")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())

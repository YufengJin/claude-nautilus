#!/usr/bin/env python3
"""Fail if the registry MCP server stops exposing exactly its three tools.

The registry is reachable only through this server -- reading its YAML directly
is forbidden, because a registry you can `cat` gets copy-pasted into a second
one. That makes the tool surface an interface: a renamed or dropped tool breaks
every skill that queries it, and it breaks them at model-call time, where the
failure looks like the model being unable to find a benchmark.

Three assertions, and each one has a distinct failure it catches:

* the tool NAMES are exactly the expected set -- a rename is invisible to
  everything else in this repo;
* `list_benchmarks()` returns a non-zero count -- an empty registry answers
  every query successfully and unhelpfully;
* every tool has a non-empty description -- the description is what the model
  selects on, so a blank one is a tool that exists and is never chosen.

This lived as a heredoc inside `.github/workflows/validate.yml`, where it could
not be run locally at all, and it reached into `mcp._tool_manager` -- a private
FastMCP attribute -- because the public `list_tools()` is async. It now awaits
the public API, so an SDK refactor of that private attribute cannot turn this
gate into an AttributeError that reads like a drift failure.

Requires `mcp[cli]`, which is pinned `>=1.2,<2` in pyproject and in uv.lock.
The bound is load-bearing: FastMCP moved out of the SDK into its own
distribution at 2.0, so `mcp.server.fastmcp` does not exist there. CI used to
install an unpinned `mcp[cli]>=1.2.0` and, the day 2.0 shipped, resolved past
the move and failed with `No module named 'mcp.server.fastmcp'`.

Exit status: 0 when the surface matches, 1 otherwise.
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

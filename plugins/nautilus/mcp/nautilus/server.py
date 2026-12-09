#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = [
#   "mcp[cli]>=1.2,<2",
#   "pyyaml>=6.0",
# ]
# ///
"""nautilus registry -- a read-only MCP server over the verified benchmark index.

Nothing at runtime writes the registry; adding an entry is a reviewed repo
change (see ../README.md). All reading lives in `registry.py`, which has no MCP
dependency, so the server, the CI gate and the shell CLI give one answer.
"""

from __future__ import annotations

import sys
from pathlib import Path

from mcp.server.fastmcp import FastMCP

sys.path.insert(0, str(Path(__file__).resolve().parent))

import registry  # noqa: E402  (needs the path entry above)

mcp = FastMCP("nautilus-registry")


@mcp.tool()
def list_benchmarks(status: str | None = "verified", category: str | None = None) -> dict:
    """List benchmarks in the nautilus registry.

    Defaults to the verified ones -- a maintainer built the image and verified it
    locally; `image_pullable` says whether it can be pulled. Pass status=null to include unverified entries: those have a
    source pin, a spec or the stated reason there is none, and no verified image.

    `category` filters on il | rl | mixed.

    Returns {count, benchmarks, formatted_table}. `benchmarks` holds the table's
    fields, as recorded, for each entry; lookup_benchmark returns an entry in
    full, with its notes, branch and digest. A null `spec` means
    get_benchmark_spec returns the reason there is none.
    """
    return registry.list_benchmarks(status, category)


@mcp.tool()
def lookup_benchmark(name_or_url: str) -> dict:
    """Find one benchmark by name or by GitHub URL, tolerating forks.

    Match priority, first hit wins: exact name, exact URL, URL basename against
    the entry name case-insensitively, then both sides lowercased with trailing
    digits and punctuation stripped. The last rule is why a fork at
    `github.com/someone/ManiSkill3` finds the `maniskill` entry.

    Returns {found, benchmark, match_type} or {found: false, reason}. When the
    entry's image is not anonymously pullable, the result also carries
    `image_hint`: the benchmark is still supported -- rebuild from the entry's own
    branch/commit pin (a `build` block records the verified command when one
    exists) instead of re-packaging the upstream project.
    """
    return registry.lookup_benchmark(name_or_url)


@mcp.tool()
def get_benchmark_spec(name: str) -> dict:
    """Read a registered benchmark's observation/action spec.

    The spec states, per camera, the frame layout, dtype, numeric range, colour
    order and image origin; per state key, the ordered component layout; and for
    the action, its control space, per-dimension bounds and units. It is what
    lets a policy bind to the benchmark without a hand-written adapter.

    `name` is the `name` field of a registry entry, not a path. Returns
    {found, spec, formatted_spec} or {found: false, reason} -- and when the benchmark is
    registered but deliberately ships no spec, the reason says so and
    `registered` is true.
    """
    return registry.get_benchmark_spec(name)


if __name__ == "__main__":
    mcp.run()

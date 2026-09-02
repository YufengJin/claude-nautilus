#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = [
#   "mcp[cli]>=1.2,<2",
#   "pyyaml>=6.0",
# ]
# ///
"""nautilus registry -- a read-only MCP server over the verified benchmark index.

Three tools, all read-only. Adding an entry is a maintainer flow that edits
`data/benchmarks.yaml` and `specs/benchmarks/` in this repository and goes
through review; nothing at runtime can write here, which is what makes "the
registry says X" a single answer rather than a per-session one.

The dependency list above is PEP 723 inline metadata: `uv run server.py`
installs exactly these and nothing else, so the launch command in every host's
config is the same string and there is no second copy of the dependency list to
drift. Under a plain interpreter that already has `mcp` and `pyyaml`,
`python3 server.py` works too.

All registry reading lives in `registry.py`, which has no MCP dependency. Run
that file directly to query the registry from a shell or from CI.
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

    Defaults to the verified ones -- those with a published image whose digest
    is pinned here. Pass status=null to include unverified entries: those are
    benchmarks the registry knows the source pin and observation/action spec for
    but has no image of yet, which is still most of what you need to package one.

    `category` filters on il | rl | mixed.

    Returns {count, benchmarks, formatted_table}. Each entry carries a `spec`
    field: the name to pass to get_benchmark_spec, or null with a
    `spec_absent_reason` saying why there is none.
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
    `image_hint`: half the verified images live in a private namespace, and a
    `denied: requested access` on the pull means the distribution is closed, not
    that the benchmark is unsupported -- rebuild from the entry's own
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
    {found, spec} or {found: false, reason} -- and when the benchmark is
    registered but deliberately ships no spec, the reason says so and
    `registered` is true.
    """
    return registry.get_benchmark_spec(name)


if __name__ == "__main__":
    mcp.run()

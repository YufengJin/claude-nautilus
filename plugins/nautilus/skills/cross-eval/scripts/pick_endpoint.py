#!/usr/bin/env python3
"""Choose a serving port and a container name that collide with nothing.

Exists so that a name collision is resolved by picking another name rather than
by removing somebody else's container. This script only reads: it never stops,
removes, or execs into anything.

Exit codes:
    0  a free endpoint was chosen; JSON on stdout
    2  invalid arguments, an address this machine cannot bind, or no free port in the scan
    4  a specific --port was requested and something already holds it
"""

from __future__ import annotations

import argparse
import errno
import itertools
import json
import socket
import subprocess
import sys

MAX_PORT_SCAN = 200
MAX_PORT = 65535


def port_is_free(host: str, port: int) -> bool:
    """False only when the port is held; any other bind error is raised."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind((host, port))
        except OSError as exc:
            if exc.errno != errno.EADDRINUSE:
                raise
            return False
    return True


def existing_container_names() -> tuple[set[str], str | None]:
    """All container names the local daemon knows, or a reason we could not ask."""
    try:
        proc = subprocess.run(
            ["docker", "ps", "-a", "--format", "{{.Names}}"],
            capture_output=True, text=True, timeout=20, check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return set(), f"docker unavailable: {exc}"
    if proc.returncode != 0:
        return set(), f"docker ps failed: {proc.stderr.strip()[:200]}"
    return {n.strip() for n in proc.stdout.splitlines() if n.strip()}, None


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="pick_endpoint.py",
        description="Pick a free port and an unused container name without touching anything.",
    )
    p.add_argument("--host", default="127.0.0.1", help="address the server will bind")
    p.add_argument("--port", type=int, default=None,
                   help="required port. If busy this fails rather than silently moving.")
    p.add_argument("--start-port", type=int, default=8000,
                   help="first port to try when --port is not given")
    p.add_argument("--name", default=None, help="preferred container name")
    args = p.parse_args(argv)

    first = args.start_port if args.port is None else args.port
    if not 1 <= first <= MAX_PORT:
        p.error(f"port {first} is not in 1..{MAX_PORT}")
    last = min(first + MAX_PORT_SCAN - 1, MAX_PORT) if args.port is None else first
    try:
        chosen = next((n for n in range(first, last + 1) if port_is_free(args.host, n)), None)
    except OSError as exc:
        p.error(f"cannot bind {args.host}: {exc}")
    if chosen is None:
        if args.port is None:
            p.error(f"no free port in {first}..{last}")
        print(
            f"error: port {args.port} on {args.host} is already in use. It was requested "
            f"explicitly, so it will not be silently changed. Free it, or re-run asking "
            f"for a different port.",
            file=sys.stderr,
        )
        return 4
    out: dict = {"host": args.host, "port": chosen, "port_requested": args.port is not None}

    if args.name:
        taken, why_not = existing_container_names()
        numbered = (f"{args.name}-{n}" for n in itertools.count(2))
        out["container_name"] = next(
            name for name in itertools.chain([args.name], numbered) if name not in taken)
        # null when the names could not be checked
        out["container_name_collided"] = None if why_not else args.name in taken
        if why_not:
            out["container_name_note"] = why_not

    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())

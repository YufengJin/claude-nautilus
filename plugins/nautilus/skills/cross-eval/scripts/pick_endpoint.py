#!/usr/bin/env python3
"""Choose a serving port and a container name that collide with nothing.

Exists so that a name collision is resolved by picking another name rather than
by removing somebody else's container. This script only reads: it never stops,
removes, or execs into anything.

Exit codes:
    0  a free endpoint was chosen; JSON on stdout
    4  a specific --port was requested and something already holds it
"""

from __future__ import annotations

import argparse
import json
import socket
import subprocess
import sys

MAX_PORT_SCAN = 200
MAX_NAME_SCAN = 100


def port_is_free(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind((host, port))
        except OSError:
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

    out: dict = {"host": args.host}

    if args.port is not None:
        if not port_is_free(args.host, args.port):
            print(
                f"error: port {args.port} on {args.host} is already in use. It was requested "
                f"explicitly, so it will not be silently changed. Free it, or re-run asking "
                f"for a different port.",
                file=sys.stderr,
            )
            return 4
        out["port"] = args.port
        out["port_requested"] = True
    else:
        chosen = None
        for candidate in range(args.start_port, args.start_port + MAX_PORT_SCAN):
            if port_is_free(args.host, candidate):
                chosen = candidate
                break
        if chosen is None:
            print(f"error: no free port in {args.start_port}..{args.start_port + MAX_PORT_SCAN - 1}",
                  file=sys.stderr)
            return 4
        out["port"] = chosen
        out["port_requested"] = False

    if args.name:
        taken, why_not = existing_container_names()
        out["container_name"] = args.name
        if args.name in taken:
            for n in range(2, MAX_NAME_SCAN):
                candidate = f"{args.name}-{n}"
                if candidate not in taken:
                    out["container_name"] = candidate
                    break
            out["container_name_collided"] = True
        else:
            out["container_name_collided"] = False
        if why_not:
            out["container_name_note"] = why_not

    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())

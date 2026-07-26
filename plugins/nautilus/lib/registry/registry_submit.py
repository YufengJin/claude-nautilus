#!/usr/bin/env python3
"""Append an unverified entry to mcp/nautilus/data/benchmarks.yaml.

Text append, never a YAML round-trip: the rest of the file keeps its comments,
its blank lines and its byte order, so the diff in review is the new entry and
nothing else.

There is one registry and it holds benchmarks. A policy's compatibility is
decided per connection by the policy-websocket handshake rather than by a list
somebody maintained by hand, so there is nothing left for a policy registry to
be right about.

    registry_submit.py --name <name> --user-id <gh-user> --github <url>
        --branch <branch> --commit <sha> --category {il|rl|mixed}
        (--image <tag> | --docker-user <user>) --image-digest sha256:<...>
        (--spec <name> | --spec-absent-reason <text>)
        [--tag-from-local <tag>] [--push] [--notes <text>] [--dry-run]

The entry lands as `status: unverified`. `registry_verify.py` promotes it once
the image is somewhere anyone can pull from.

Exit codes: 0 ok, 1 bad args, 2 duplicate name, 3 docker step failed.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import os
import re
import subprocess
import sys
from pathlib import Path

PLUGIN_ROOT = Path(os.environ.get("CLAUDE_PLUGIN_ROOT") or Path(__file__).resolve().parents[2])
BENCH_YAML = PLUGIN_ROOT / "mcp" / "nautilus" / "data" / "benchmarks.yaml"
SPEC_DIR = PLUGIN_ROOT / "mcp" / "nautilus" / "specs" / "benchmarks"

#: Short enough to type, long enough that "n/a" does not clear it. Matched to
#: lib/ci/validate_registry.py, which rejects the entry otherwise.
MIN_REASON_CHARS = 60


def _quote(s: str) -> str:
    """YAML single-quoted scalar; doubles internal quotes.

    Dates go through here too. Unquoted `2026-07-26` is a `datetime.date` to
    PyYAML, and a plain json.dumps of the entry then refuses to serialise it.
    """
    return "'" + s.replace("'", "''") + "'"


def _entry_block(args: argparse.Namespace) -> str:
    lines = [
        f"- name: {args.name}",
        "  status: unverified",
        f"  category: {args.category}",
        f"  image: {args.image}",
        f"  image_digest: {args.image_digest}",
        f"  github: {args.github}",
        f"  branch: {args.branch}",
        f"  commit: {args.commit}",
        f"  user_id: {args.user_id}",
        f"  submitted_at: {_quote(args.submitted_at)}",
    ]
    if args.spec:
        lines.append(f"  spec: {args.spec}")
    else:
        lines.append("  spec: null")
        lines.append(f"  spec_absent_reason: {_quote(args.spec_absent_reason)}")
    lines.append(f"  notes: {_quote(args.notes)}")
    return "\n" + "\n".join(lines) + "\n"


def _name_exists(text: str, name: str) -> bool:
    return bool(re.search(rf"^- name: {re.escape(name)}\s*$", text, re.MULTILINE))


def _next_steps(name: str) -> str:
    return (
        "\n[next steps] open a PR from the plugin repo root:\n"
        f"  git checkout -b registry/submit-{name}\n"
        "  git add plugins/nautilus/mcp/nautilus/data/benchmarks.yaml\n"
        f"  git commit -m 'submit(benchmark): {name}'\n"
        f"  git push -u origin registry/submit-{name}\n"
        "  gh pr create --fill\n"
    )


def _run(cmd: list[str], why: str, hint: str) -> int:
    print(f"[step] {' '.join(cmd)}", file=sys.stderr)
    rc = subprocess.run(cmd, check=False).returncode
    if rc != 0:
        print(f"[error] {why} failed (rc={rc}); nothing written. {hint}", file=sys.stderr)
    return rc


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--name", required=True)
    p.add_argument("--user-id", dest="user_id", required=True, help="GitHub username; who to ask about this entry.")
    p.add_argument("--github", required=True)
    p.add_argument("--branch", required=True)
    p.add_argument("--commit", required=True, help="7-40 hex characters, from `git ls-remote`.")
    p.add_argument("--category", required=True, choices=["il", "rl", "mixed"])
    p.add_argument("--image-digest", dest="image_digest", required=True, help="From `docker manifest inspect`.")
    p.add_argument(
        "--docker-user",
        dest="docker_user",
        default=None,
        help="Docker Hub username, which need not equal --user-id. With no --image the tag "
        "becomes <docker-user>/<name>:latest, so nobody hand-types it.",
    )
    p.add_argument("--image", default=None, help="Full image tag. Overrides --docker-user.")
    p.add_argument("--spec", default=None, help="Spec file stem under specs/benchmarks/. Must already exist.")
    p.add_argument(
        "--spec-absent-reason",
        dest="spec_absent_reason",
        default="",
        help="Why this entry ships no observation/action spec. get_benchmark_spec returns it "
        "verbatim, so write it for the reader who just asked and got nothing.",
    )
    p.add_argument("--tag-from-local", dest="tag_from_local", default=None, help="e.g. <name>:local")
    p.add_argument("--push", action="store_true")
    p.add_argument("--notes", default="")
    p.add_argument("--submitted-at", dest="submitted_at", default=_dt.date.today().isoformat())
    p.add_argument("--dry-run", action="store_true", help="Print the entry and exit.")
    args = p.parse_args(argv)

    if not re.fullmatch(r"[a-z][a-z0-9_-]*", args.name):
        p.error(f"--name {args.name!r} must start with a letter and hold only lowercase, digits, - or _")
    if not re.fullmatch(r"[0-9a-fA-F]{7,40}", args.commit):
        p.error(f"--commit {args.commit!r} is not a 7-40 character hex SHA")
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", args.image_digest):
        p.error(f"--image-digest {args.image_digest!r} must be sha256: followed by 64 hex characters")

    if not args.image:
        if not args.docker_user:
            p.error("give --image, or --docker-user to build <docker-user>/<name>:latest")
        args.image = f"{args.docker_user}/{args.name}:latest"
        print(f"[info] image tag: {args.image}", file=sys.stderr)

    # An entry with neither a spec nor a reason is the failure this registry was
    # rebuilt to remove: the caller gets a silent negative and cannot tell it
    # from a broken tool.
    if args.spec and args.spec_absent_reason:
        p.error("give --spec or --spec-absent-reason, not both")
    if args.spec:
        spec_path = SPEC_DIR / f"{args.spec}.json"
        if not spec_path.exists():
            p.error(f"--spec {args.spec!r} names {spec_path}, which does not exist. Land the spec first.")
    elif len(args.spec_absent_reason.strip()) < MIN_REASON_CHARS:
        p.error(
            "--spec-absent-reason must say something a reader can act on "
            f"(at least {MIN_REASON_CHARS} characters), or pass --spec"
        )

    if not BENCH_YAML.exists():
        print(f"[error] registry file not found: {BENCH_YAML}", file=sys.stderr)
        return 1
    text = BENCH_YAML.read_text(encoding="utf-8")
    if _name_exists(text, args.name):
        print(
            f"[error] '{args.name}' is already in the registry. Run registry_verify.py to "
            "promote it, or choose a different name.",
            file=sys.stderr,
        )
        return 2

    block = _entry_block(args)
    if args.dry_run:
        print(block, end="")
        return 0

    # Tag and push before writing. If the push fails, the registry must not
    # already be naming an image nobody can pull.
    if args.tag_from_local and _run(
        ["docker", "tag", args.tag_from_local, args.image],
        "docker tag",
        f"Confirm {args.tag_from_local} exists locally.",
    ):
        return 3
    if args.push and _run(
        ["docker", "push", args.image], "docker push", "Run `docker login`, or check repository permissions."
    ):
        return 3

    if not text.endswith("\n"):
        text += "\n"
    BENCH_YAML.write_text(text + block, encoding="utf-8")

    print(f"[ok] appended '{args.name}' to mcp/nautilus/data/benchmarks.yaml as status=unverified")
    print("[next] run lib/ci/validate_registry.py before opening the PR", file=sys.stderr)
    print(_next_steps(args.name), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

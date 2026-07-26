#!/usr/bin/env python3
"""
Append an unverified entry to mcp/nautilus/data/{benchmarks,policies}.yaml.

Used by the /benchmark submit and /policy submit skill flows. Pure text append:
no YAML round-trip is performed, so the existing file's formatting is preserved
exactly. The new block is written with the project's flush-left sequence style
(`- name:` aligned with `benchmarks:`, two-space sub-keys).

Usage (benchmark):
    python3 registry_submit.py \
        --kind benchmark \
        --name <name> --user-id <gh-user> --github <url> --image <docker-tag> \
        --branch <branch> --commit <short-sha> --image-digest sha256:<...> \
        --category {il|rl|mixed} --notes <text>

Usage (policy):
    python3 registry_submit.py \
        --kind policy \
        --name <name> --user-id <gh-user> --github <url> --image <docker-tag> \
        --branch <branch> --commit <short-sha> --image-digest sha256:<...> \
        --compatible-benchmarks <a,b,c> --notes <text>

The submit slash command is responsible for collecting branch/commit/digest via
`git ls-remote` and `docker manifest inspect`; this script just validates format
and writes the YAML block.

Exit codes: 0 ok, 1 bad args, 2 duplicate name.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import os
import re
import sys
from pathlib import Path


PLUGIN_ROOT = Path(os.environ.get("CLAUDE_PLUGIN_ROOT") or Path(__file__).resolve().parents[2])
DATA_DIR = PLUGIN_ROOT / "mcp" / "nautilus" / "data"

_PLURAL = {"benchmark": "benchmarks", "policy": "policies"}


def _yaml_quote(s: str) -> str:
    """Return YAML single-quoted scalar; doubles any internal single quote."""
    return "'" + s.replace("'", "''") + "'"


def _entry_block_benchmark(args: argparse.Namespace) -> str:
    return (
        f"- name: {args.name}\n"
        f"  image: {args.image}\n"
        f"  image_id: ''\n"
        f"  image_digest: {args.image_digest}\n"
        f"  size: ''\n"
        f"  github: {args.github}\n"
        f"  branch: {args.branch}\n"
        f"  commit: {args.commit}\n"
        f"  user_id: {args.user_id}\n"
        f"  category: {args.category}\n"
        f"  status: unverified\n"
        f"  submitted_at: {args.submitted_at}\n"
        f"  verified_at: ''\n"
        f"  notes: {_yaml_quote(args.notes)}\n"
    )


def _entry_block_policy(args: argparse.Namespace) -> str:
    if args.compatible_benchmarks:
        items = [b.strip() for b in args.compatible_benchmarks.split(",") if b.strip()]
        cb_inline = "[" + ", ".join(items) + "]"
    else:
        cb_inline = "[]"
    return (
        f"- name: {args.name}\n"
        f"  image: {args.image}\n"
        f"  image_id: ''\n"
        f"  image_digest: {args.image_digest}\n"
        f"  size: ''\n"
        f"  github: {args.github}\n"
        f"  branch: {args.branch}\n"
        f"  commit: {args.commit}\n"
        f"  user_id: {args.user_id}\n"
        f"  compatible_benchmarks: {cb_inline}\n"
        f"  status: unverified\n"
        f"  submitted_at: {args.submitted_at}\n"
        f"  verified_at: ''\n"
        f"  notes: {_yaml_quote(args.notes)}\n"
    )


def _name_exists(text: str, name: str) -> bool:
    pattern = re.compile(rf"^- name: {re.escape(name)}\s*$", re.MULTILINE)
    return bool(pattern.search(text))


def _ensure_top_list_present(text: str, top_key: str) -> str:
    """Replace `<top_key>: []` with `<top_key>:` so the new entry can be appended.

    If the top key already has at least one item (`<top_key>:` followed by a `- name:`
    line later in the file), no transformation is needed.
    """
    empty_pattern = re.compile(rf"^{re.escape(top_key)}:\s*\[\s*\]\s*$", re.MULTILINE)
    return empty_pattern.sub(f"{top_key}:", text, count=1)


def _next_steps_message(kind: str, name: str) -> str:
    branch = f"registry/submit-{kind}-{name}"
    plural = _PLURAL[kind]
    return (
        "\n[next steps] open a PR (run from the plugin repo root):\n"
        f"  git checkout -b {branch}\n"
        f"  git add mcp/nautilus/data/{plural}.yaml\n"
        f"  git commit -m 'submit({kind}): {name}'\n"
        f"  git push -u origin {branch}\n"
        "  gh pr create --fill   # or open the URL git push prints\n"
    )


def _policy_reminder() -> str:
    return (
        "\n[reminder] Document your checkpoint release in the repo README before\n"
        "maintainer verification:\n"
        "  - HuggingFace URL or other public weight host\n"
        "  - file names + sha256 of the released checkpoint(s)\n"
        "  - eval scores on the compatible benchmarks\n"
    )


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--kind", required=True, choices=["benchmark", "policy"])
    p.add_argument("--name", required=True)
    p.add_argument("--user-id", dest="user_id", required=True,
                   help="GitHub username — stored as user_id (reviewer ping).")
    p.add_argument("--github", required=True)
    p.add_argument("--docker-user", dest="docker_user", default=None,
                   help="Docker Hub username (may differ from --user-id). "
                        "If given without --image, image auto-constructed as "
                        "<docker_user>/<name>:latest. P0-3 fix.")
    p.add_argument("--image", default=None,
                   help="Full image tag (e.g. user/name:tag). If omitted, "
                        "constructed from --docker-user + --name + ':latest'.")
    p.add_argument("--tag-from-local", dest="tag_from_local", default=None,
                   help="If given, run 'docker tag <tag-from-local> <image>' "
                        "after validation, before yaml write. Typical value "
                        "is '<name>:local'. P0-4 fix.")
    p.add_argument("--push", action="store_true",
                   help="If set, run 'docker push <image>' after tag. P0-4 fix.")
    p.add_argument("--branch", required=True,
                   help="Git branch the entry was submitted from (e.g. main).")
    p.add_argument("--commit", required=True,
                   help="Git commit SHA, 7-40 hex chars, captured via git ls-remote.")
    p.add_argument("--image-digest", dest="image_digest", required=True,
                   help="Docker manifest digest, must start with 'sha256:'.")
    p.add_argument("--notes", default="")
    p.add_argument("--category", choices=["il", "rl", "mixed"],
                   help="Required when --kind=benchmark.")
    p.add_argument("--compatible-benchmarks", dest="compatible_benchmarks", default="",
                   help="Required when --kind=policy. Comma-separated benchmark names.")
    p.add_argument("--submitted-at", dest="submitted_at",
                   default=_dt.date.today().isoformat())
    p.add_argument("--dry-run", action="store_true",
                   help="Print the would-be entry block and exit; do not write.")
    args = p.parse_args(argv)

    # P0-3 fix: derive --image from --docker-user + --name when --image omitted.
    # Docker Hub username may differ from GitHub username (--user-id), so the two
    # are explicitly separate flags; users no longer hand-type the full image tag
    # (eliminates typos like "yufeng/" vs "yufengjin/" or missing ":latest").
    if not args.image:
        if not args.docker_user:
            p.error("must give either --image or --docker-user "
                    "(image will be auto-constructed as <docker_user>/<name>:latest)")
        args.image = f"{args.docker_user}/{args.name}:latest"
        print(f"[info] image auto-constructed: {args.image}", file=sys.stderr)

    if args.kind == "benchmark" and not args.category:
        p.error("--category is required when --kind=benchmark")
    if args.kind == "policy" and not args.compatible_benchmarks:
        # Allow empty list explicitly via --compatible-benchmarks "" but warn
        print("[info] --compatible-benchmarks is empty; this policy will not match"
              " any list_policies(compatible_benchmark=...) lookups.", file=sys.stderr)

    if not re.fullmatch(r"[a-z][a-z0-9-]*", args.name):
        p.error(f"--name {args.name!r} must be lowercase letters/digits/hyphens, "
                "starting with a letter.")

    if not re.fullmatch(r"[0-9a-fA-F]{7,40}", args.commit):
        p.error(f"--commit {args.commit!r} must be 7-40 hex chars (git SHA).")
    if not args.image_digest.startswith("sha256:") or len(args.image_digest) < 14:
        p.error(f"--image-digest {args.image_digest!r} must start with 'sha256:'.")

    yaml_path = DATA_DIR / (_PLURAL[args.kind] + ".yaml")
    top_key = _PLURAL[args.kind]
    if not yaml_path.exists():
        print(f"[error] registry file not found: {yaml_path}", file=sys.stderr)
        return 1

    text = yaml_path.read_text(encoding="utf-8")

    if _name_exists(text, args.name):
        print(f"[error] entry '{args.name}' already exists in {yaml_path.name}.\n"
              f"        run /{args.kind} verify {args.name} to graduate it, or pick"
              f" a different --name.", file=sys.stderr)
        return 2

    block = (_entry_block_benchmark(args) if args.kind == "benchmark"
             else _entry_block_policy(args))

    if args.dry_run:
        print(block, end="")
        return 0

    # P0-4 fix: optionally tag local image + push to Hub BEFORE writing yaml.
    # Order matters — if push fails, no yaml entry should reference an image
    # that doesn't exist on the registry anyone can pull from.
    if args.tag_from_local:
        import subprocess
        print(f"[step] docker tag {args.tag_from_local} {args.image}", file=sys.stderr)
        rc = subprocess.run(
            ["docker", "tag", args.tag_from_local, args.image], check=False
        ).returncode
        if rc != 0:
            print(f"[error] docker tag failed (rc={rc}); aborting before yaml write. "
                  f"Hint: confirm image '{args.tag_from_local}' exists locally "
                  "(docker images | grep ...).", file=sys.stderr)
            return 3

    if args.push:
        import subprocess
        print(f"[step] docker push {args.image}", file=sys.stderr)
        rc = subprocess.run(["docker", "push", args.image], check=False).returncode
        if rc != 0:
            print(f"[error] docker push failed (rc={rc}); aborting before yaml write. "
                  "Hint: 'docker login' first, or check Hub repo permissions.",
                  file=sys.stderr)
            return 3

    text = _ensure_top_list_present(text, top_key)
    if not text.endswith("\n"):
        text += "\n"
    text += block

    yaml_path.write_text(text, encoding="utf-8")

    print(f"[ok] appended '{args.name}' to mcp/nautilus/data/{_PLURAL[args.kind]}.yaml "
          f"as status=unverified")
    print(_next_steps_message(args.kind, args.name), end="")
    if args.kind == "policy":
        print(_policy_reminder(), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

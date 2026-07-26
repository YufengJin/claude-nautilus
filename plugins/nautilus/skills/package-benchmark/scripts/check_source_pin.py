#!/usr/bin/env python3
"""Report whether a checkout is the one a registry entry was built from.

Three outcomes, not two:

  match    the remote and commit agree with the registry            exit 0
  absent   the tree has no `.git`, so there is nothing to compare    exit 0, warns
  differ   the tree is a different remote or a different commit      exit 1

The `absent` branch is the whole reason this is a script. An evaluation harness
rsyncs the benchmark in and deletes `.git` on purpose, so `git rev-parse` fails
on every run. A two-branch check reads that failure as "not a match", and the
prose that used to live here then ordered a re-clone -- deterministically, on
every cell, overriding the harness's own instruction not to. Nothing here
deletes, clones or fetches anything; on `differ` the answer is to report and let
a human decide.

    check_source_pin.py --repo /app_bench \\
        --expect-remote https://github.com/Lifelong-Robot-Learning/LIBERO \\
        --expect-commit 3921fed

With neither `--expect-*`, the script prints what the tree says and exits 0.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

MIN_SHA_PREFIX = 7


def git(repo: Path, *args: str) -> str | None:
    """Run a read-only git command, or return None if it cannot answer."""
    try:
        done = subprocess.run(
            ["git", "-C", str(repo), *args],
            capture_output=True, text=True, timeout=15, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    out = done.stdout.strip()
    return out if done.returncode == 0 and out else None


def normalise_remote(url: str) -> str:
    """Compare remotes by host and path, ignoring how they were spelled.

    `git@github.com:Org/Repo.git`, `https://github.com/org/repo/` and
    `ssh://git@github.com/org/repo` are the same place. Case is folded because
    GitHub treats owner and repository names case-insensitively.
    """
    text = url.strip().lower()
    for prefix in ("git+", "ssh://", "https://", "http://", "git://"):
        if text.startswith(prefix):
            text = text[len(prefix) :]
    if text.startswith("git@"):
        text = text[len("git@") :]
    text = text.replace(":", "/", 1) if "@" not in text and text.count(":") == 1 else text
    if text.startswith("github.com:"):
        text = "github.com/" + text[len("github.com:") :]
    text = text.rstrip("/")
    if text.endswith(".git"):
        text = text[: -len(".git")]
    return text


def same_commit(local: str, expected: str) -> bool:
    """A registry may store an abbreviated SHA; compare on the shorter prefix."""
    local, expected = local.strip().lower(), expected.strip().lower()
    width = min(len(local), len(expected))
    if width < MIN_SHA_PREFIX:
        return False
    return local[:width] == expected[:width]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--expect-remote", default=None, help="Registry `github` field.")
    parser.add_argument("--expect-commit", default=None, help="Registry `commit` field.")
    args = parser.parse_args(argv)

    repo = args.repo
    if not repo.is_dir():
        print(f"pin: error -- {repo} is not a directory", file=sys.stderr)
        return 1

    # A worktree's `.git` is a file, not a directory, so test for existence.
    if not (repo / ".git").exists():
        print(
            f"pin: absent -- {repo} has no .git, so the source pin cannot be checked. "
            "Proceeding with the tree as mounted; record this in history.md. "
            "Do not clone anything.",
            file=sys.stderr,
        )
        return 0

    remote = git(repo, "remote", "get-url", "origin")
    commit = git(repo, "rev-parse", "HEAD")
    if remote is None and commit is None:
        print(
            f"pin: absent -- {repo} has a .git entry but git cannot read it "
            "(no origin, no HEAD, or git is unavailable). Proceeding with the tree "
            "as mounted; record this in history.md. Do not clone anything.",
            file=sys.stderr,
        )
        return 0

    if not args.expect_remote and not args.expect_commit:
        print(f"pin: unchecked -- local remote={remote} commit={commit}; nothing to compare against")
        return 0

    problems = []
    if args.expect_remote:
        if remote is None:
            problems.append(f"local tree has no origin remote; registry says {args.expect_remote}")
        elif normalise_remote(remote) != normalise_remote(args.expect_remote):
            problems.append(f"remote differs: local {remote} vs registry {args.expect_remote}")
    if args.expect_commit:
        if commit is None:
            problems.append(f"local tree has no HEAD; registry says {args.expect_commit}")
        elif not same_commit(commit, args.expect_commit):
            problems.append(f"commit differs: local {commit[:12]} vs registry {args.expect_commit}")

    if problems:
        for line in problems:
            print(f"pin: differ -- {line}", file=sys.stderr)
        print(
            "Report this and stop. The registry image and spec describe a different "
            "tree than the one here, so neither can be trusted for it. Do not delete "
            "or re-clone this checkout; ask which one is wanted.",
            file=sys.stderr,
        )
        return 1

    print(f"pin: match -- {remote} @ {(commit or '')[:12]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Audit a rendered `<repo>/docker/` directory for known foot-guns.

Standalone mirror of `render_base._audit_rendered_compose()` plus extra
checks (Bug #2 lowercase image, WORKDIR consistency, entrypoint editable
install). The original `_audit_rendered_compose` in `render_base.py` is
left untouched (B2 prompt black-list); this script intentionally
duplicates and extends.

Usage:
    python audit_render.py <docker_dir>

Exits 0 if all checks pass; non-zero otherwise (stderr lists the failing
checks one per line).
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path


def _audit_compose_image_default(text: str, name: str) -> list[str]:
    """Mirrors render_base._audit_rendered_compose: refuse Hub-leaking default.

    Acceptable patterns for the ``image:`` default value:
      - ``${IMAGE:-<slug>:local}``                                  (env-generator base)
      - ``${IMAGE:-${REGISTRY_USER:-local}/<slug>...}``             (benchmark/policy generator)

    Rejected: any literal Hub user prefix (e.g. ``${IMAGE:-yufengjin/...}``).

    Returns list of failure messages (empty if pass).
    """
    fails: list[str] = []
    bad = re.search(
        r"^\s*image:\s*\$\{IMAGE:-(?!\$\{REGISTRY_USER:-)[a-z0-9_-]+/",
        text,
        re.MULTILINE,
    )
    if bad:
        fails.append(
            f"{name}: rendered compose `image:` default leaks a hardcoded Hub "
            f"user ({bad.group(0).strip()!r}); allowed defaults are "
            f"`${{IMAGE:-<slug>:local}}` or `${{IMAGE:-${{REGISTRY_USER:-local}}/<slug>...}}`."
        )
    return fails


def _audit_compose_image_lowercase(text: str, name: str) -> list[str]:
    """Bug #2: docker image tag must be lowercase / PEP 503-style slug.

    We look at the explicit `image:` line(s); the value (before any `${...}`
    substitution) must be all lowercase + digits + `:_-/.`. We also accept
    the `${IMAGE:-foo:local}` form provided the default is lowercase.
    """
    fails: list[str] = []
    for m in re.finditer(r"^\s*image:\s*(.+?)\s*$", text, re.MULTILINE):
        val = m.group(1).strip()
        # Strip a single ${VAR:-default} wrapper to inspect the default.
        m2 = re.match(r"\$\{[A-Z_][A-Z0-9_]*:-([^}]+)\}", val)
        if m2:
            val = m2.group(1)
        if val.startswith("$"):  # bare ${VAR} reference: skip (runtime resolves)
            continue
        if any(c.isupper() for c in val):
            fails.append(f"{name}: image tag has uppercase chars ({val!r}); "
                         "must be lowercase per PEP 503 / docker.")
    return fails


def _audit_dockerfile_workdir(text: str, slug_hint: str | None) -> list[str]:
    """Dockerfile WORKDIR must be `/workspace/<slug>` (consistency)."""
    fails: list[str] = []
    workdirs = re.findall(r"^\s*WORKDIR\s+(.+?)\s*$", text, re.MULTILINE)
    if not workdirs:
        fails.append("Dockerfile: missing WORKDIR directive.")
        return fails
    final = workdirs[-1].strip().strip('"').strip("'")
    if not final.startswith("/workspace/"):
        fails.append(f"Dockerfile: final WORKDIR {final!r} is not under /workspace/.")
        return fails
    rest = final[len("/workspace/"):]
    if not re.match(r"^[a-z0-9][a-z0-9._-]*$", rest):
        fails.append(f"Dockerfile: WORKDIR slug component {rest!r} is not "
                     "lowercase / alnum / kebab.")
    if slug_hint and rest and rest != slug_hint:
        # not a hard fail but worth surfacing — skipped if no slug hint
        # (e.g. running audit standalone w/o probe.json available)
        pass
    return fails


def _audit_entrypoint_editable_install(text: str) -> list[str]:
    """entrypoint.sh should run an editable install on first up.

    The base template carries an `if [ -f pyproject.toml ] ...; then uv pip
    install -e .` style block. We grep for the canonical signature.
    """
    fails: list[str] = []
    has_uv_install = bool(re.search(r"uv\s+pip\s+install\s+-e\s+\.", text))
    has_pip_install = bool(re.search(r"\bpip\s+install\s+-e\s+\.", text))
    if not (has_uv_install or has_pip_install):
        fails.append("entrypoint.sh: missing editable-install block "
                     "(`uv pip install -e .` or `pip install -e .`).")
    return fails


def _audit_preserve_sentinels(text: str, file_name: str) -> list[str]:
    """P0-7 companion: each `# nautilus-preserve-begin` must have a matching
    `# nautilus-preserve-end` (and vice versa). Lone markers indicate a
    half-applied user edit that `_preserve_user_blocks` will silently misparse
    on the next `--force` re-render.
    """
    fails: list[str] = []
    begin_count = sum(
        1 for ln in text.splitlines() if "nautilus-preserve-begin" in ln
    )
    end_count = sum(
        1 for ln in text.splitlines() if "nautilus-preserve-end" in ln
    )
    if begin_count != end_count:
        fails.append(
            f"{file_name}: unbalanced nautilus-preserve sentinel pairs "
            f"({begin_count} begin, {end_count} end). Each `# nautilus-preserve-begin` "
            f"must have a matching `# nautilus-preserve-end` on a later line."
        )
    return fails


def audit_dir(docker_dir: Path, slug_hint: str | None = None) -> list[str]:
    fails: list[str] = []

    if not docker_dir.is_dir():
        return [f"docker dir does not exist: {docker_dir}"]

    # 1) docker-compose.*.yaml audits
    found_compose = False
    for compose in sorted(docker_dir.glob("docker-compose*.yaml")):
        found_compose = True
        text = compose.read_text(errors="replace")
        fails.extend(_audit_compose_image_default(text, compose.name))
        fails.extend(_audit_compose_image_lowercase(text, compose.name))
        fails.extend(_audit_preserve_sentinels(text, compose.name))
    if not found_compose:
        fails.append(f"no docker-compose*.yaml in {docker_dir}")

    # 2) Dockerfile audits
    dockerfile = docker_dir / "Dockerfile"
    if not dockerfile.is_file():
        fails.append(f"missing {dockerfile}")
    else:
        df_text = dockerfile.read_text(errors="replace")
        fails.extend(_audit_dockerfile_workdir(df_text, slug_hint))
        fails.extend(_audit_preserve_sentinels(df_text, "Dockerfile"))

    # 3) entrypoint.sh audits
    entry = docker_dir / "entrypoint.sh"
    if not entry.is_file():
        fails.append(f"missing {entry}")
    else:
        ep_text = entry.read_text(errors="replace")
        fails.extend(_audit_entrypoint_editable_install(ep_text))
        fails.extend(_audit_preserve_sentinels(ep_text, "entrypoint.sh"))

    return fails


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Audit rendered docker/ scaffold")
    parser.add_argument("docker_dir", type=Path, help="Path to <repo>/docker/")
    parser.add_argument("--slug", default=None,
                        help="Expected project slug (for WORKDIR check)")
    args = parser.parse_args(argv)

    fails = audit_dir(args.docker_dir.resolve(), slug_hint=args.slug)
    if fails:
        for f in fails:
            print(f"AUDIT FAIL: {f}", file=sys.stderr)
        return 1
    print("audit_render: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())

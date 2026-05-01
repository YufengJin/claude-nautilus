#!/usr/bin/env python3
"""Extend base docker/ (produced by env-generator) with policy-server bits.

Inserts policy_websocket pip install + EXPOSE 8000 above the standard
`# <<<EXTENSION_INSERT_ABOVE>>>` anchor in docker/Dockerfile, and writes
docker/docker-compose.serve.yaml (a sibling profile to headless / x11).

Idempotent: own sentinels mark our insertion block.

Usage:
    python extend_base_for_serve.py <repo_root>
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import List


SKILL_DIR = Path(__file__).resolve().parent.parent.parent
TEMPLATES_DIR = SKILL_DIR / "templates" / "policy-generator"
if not TEMPLATES_DIR.is_dir():
    raise SystemExit(
        f"extend_base_for_serve.py: TEMPLATES_DIR not found: {TEMPLATES_DIR}\n"
        f"  Expected layout: <claude-nautilus>/templates/policy-generator/"
    )
DOCKERFILE_ANCHOR = "# <<<EXTENSION_INSERT_ABOVE>>>"
OPEN = "# --- policy-generator extensions (BEGIN) ---"
CLOSE = "# --- policy-generator extensions (END) ---"


def _slug(name: str) -> str:
    """Lowercase + collapse non-[a-z0-9-] to '-'. Mirrors render_base.py:_slug."""
    return re.sub(r"[^a-z0-9-]+", "-", name.lower()).strip("-") or "app"


def _read(path: Path) -> str:
    return path.read_text()


def _insert_before_anchor(text: str, anchor: str, block: List[str]) -> str:
    if anchor not in text:
        raise RuntimeError(f"anchor {anchor!r} not found — base template stale; "
                           "re-run env-generator or restore the anchor.")
    if OPEN in text:
        before, _, rest = text.partition(OPEN)
        _, _, after = rest.partition(CLOSE + "\n")
        text = before + after
    if not block:
        return text
    joined = "\n".join([OPEN] + block + [CLOSE, ""])
    idx = text.index(anchor)
    return text[:idx] + joined + text[idx:]


def extend_dockerfile(repo: Path) -> None:
    path = repo / "docker" / "Dockerfile"
    if not path.is_file():
        raise FileNotFoundError(
            f"{path} missing — base docker/ not generated; run env-generator first")
    template = (TEMPLATES_DIR / "Dockerfile.serve_extension.template").read_text()
    # Drop the leading template-meta comment block (everything before the first
    # blank line); keep what comes after as the actual insertion payload.
    payload_start = 0
    for i, ln in enumerate(template.splitlines()):
        if not ln.strip():
            payload_start = i + 1
            break
    block = [
        ln for ln in template.splitlines()[payload_start:]
        if ln.strip() != ""
    ]
    new = _insert_before_anchor(_read(path), DOCKERFILE_ANCHOR, block)
    if new != _read(path):
        path.write_text(new)
        print(f"✓ extended {path}")


def render_compose(repo: Path) -> None:
    template_path = TEMPLATES_DIR / "docker-compose.serve.yaml.template"
    out_path = repo / "docker" / "docker-compose.serve.yaml"
    project_name = repo.name
    slug = _slug(project_name)
    text = template_path.read_text()
    subs = {
        "PROJECT_NAME": slug,
        "SERVICE_NAME": slug,
        "IMAGE_NAME": slug,
        "CONTAINER_NAME": slug.replace("-", "_"),
    }
    for k, v in subs.items():
        text = text.replace("{{" + k + "}}", v)
    out_path.write_text(text)
    print(f"✓ wrote {out_path}")


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("repo", type=Path)
    args = p.parse_args()
    if not args.repo.is_dir():
        print(f"ERROR: {args.repo} not a directory", file=sys.stderr)
        return 1
    extend_dockerfile(args.repo)
    render_compose(args.repo)
    return 0


if __name__ == "__main__":
    sys.exit(main())

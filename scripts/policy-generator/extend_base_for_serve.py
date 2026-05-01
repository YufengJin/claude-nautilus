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


def render_compose(repo: Path,
                   server_script: str = "policy_server.py",
                   compose_name: str = "docker-compose.serve.yaml") -> None:
    template_path = TEMPLATES_DIR / "docker-compose.serve.yaml.template"
    out_path = repo / "docker" / compose_name
    project_name = repo.name
    slug = _slug(project_name)
    text = template_path.read_text()
    # Cross-eval composes need a distinct container_name to coexist with the
    # naive serve container under the same docker daemon. The template renders
    # `{{CONTAINER_NAME}}_serve{{CONTAINER_SUFFIX}}` — derive the suffix from
    # the compose filename when it deviates from the default.
    if compose_name == "docker-compose.serve.yaml":
        container_suffix = ""
    else:
        # docker-compose.serve.<bench>.yaml → suffix `_<bench>` → final
        # container_name `<slug>_serve_<bench>`.
        stem = compose_name.replace("docker-compose.serve.", "").replace(".yaml", "")
        container_suffix = ("_" + stem) if stem else ""
    subs = {
        "PROJECT_NAME": slug,
        "SERVICE_NAME": slug,
        "IMAGE_NAME": slug,
        "CONTAINER_NAME": slug.replace("-", "_"),
        "CONTAINER_SUFFIX": container_suffix,
        "SERVER_SCRIPT_NAME": server_script,
    }
    for k, v in subs.items():
        text = text.replace("{{" + k + "}}", v)
    out_path.write_text(text)
    print(f"✓ wrote {out_path} (server script: {server_script})")


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("repo", type=Path)
    p.add_argument("--server-script", default="policy_server.py",
                   help="Filename under scripts/ for the compose entrypoint "
                        "(default: policy_server.py; use policy_server_naive.py "
                        "for the naive policy-generator flow, or "
                        "policy_server_<bench>.py for cross-eval)")
    p.add_argument("--compose-name", default="docker-compose.serve.yaml",
                   help="Output filename under docker/ for the compose file "
                        "(default: docker-compose.serve.yaml; use "
                        "docker-compose.serve.<bench>.yaml for cross-eval — "
                        "container_name auto-suffixed to avoid collision)")
    p.add_argument("--compose-only", action="store_true",
                   help="Skip the Dockerfile pip patch (already applied by an "
                        "earlier run) and only render the compose file. Used "
                        "by /nautilus:eval to add a per-benchmark compose without "
                        "double-patching the base Dockerfile.")
    args = p.parse_args()
    if not args.repo.is_dir():
        print(f"ERROR: {args.repo} not a directory", file=sys.stderr)
        return 1
    if not args.compose_only:
        extend_dockerfile(args.repo)
    render_compose(args.repo,
                   server_script=args.server_script,
                   compose_name=args.compose_name)
    return 0


if __name__ == "__main__":
    sys.exit(main())

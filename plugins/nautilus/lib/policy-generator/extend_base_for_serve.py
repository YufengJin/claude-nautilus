#!/usr/bin/env python3
"""Extend base docker/ (produced by env-generator) with policy-server bits.

Inserts policy_websocket pip install + EXPOSE 8000 above the standard
`# <<<EXTENSION_INSERT_ABOVE>>>` anchor in docker/Dockerfile, and writes
docker/docker-compose.serve.yaml (a sibling profile to headless / x11).

The serve compose mirrors the env-generator headless compose for runtime
plumbing — workspace mount path, runtime mounts, runtime env vars — so the
policy server lands in the same filesystem layout the rest of the env-gen
pipeline already validated. Sources, in order:

  1. Workspace mount path: parsed from docker/docker-compose.headless.yaml's
     ``..:/workspace/<dir>`` line (env-gen may have post-edited the slug to
     match the Dockerfile's WORKDIR if pyproject.toml's `[project] name`
     differs from the repo dir name — e.g. repo `openpi-no-libero` with
     pyproject `name = "openpi"` ⇒ WORKDIR `/workspace/openpi`).
  2. Runtime mounts + env: read from ``.nautilus/install_plan.json`` and
     injected at the new ``<<<EXTENSION_*_INSERT_ABOVE>>>`` anchors in the
     serve compose (parity with env-gen's `_apply_runtime_mounts_and_env`).

Idempotent: own sentinels mark the Dockerfile insertion block.

Usage:
    python extend_base_for_serve.py <repo_root>
"""
from __future__ import annotations

import argparse
import json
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

# Anchors inside the serve compose where extra env / volume lines are spliced
# in. Mirror env-generator's `_COMPOSE_ENV_ANCHOR` / `_COMPOSE_VOLUME_ANCHOR`
# string values verbatim so a future refactor can share one constant.
_COMPOSE_ENV_ANCHOR = "# <<<EXTENSION_ENV_INSERT_ABOVE>>>"
_COMPOSE_VOLUME_ANCHOR = "# <<<EXTENSION_VOLUME_INSERT_ABOVE>>>"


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


def _insert_above_anchor(text: str, anchor: str, lines: List[str]) -> str:
    """Insert ``lines`` directly above the line containing ``anchor``.

    Mirrors render_base._insert_above_anchor so that the serve compose and the
    headless compose end up with byte-identical injection layout.
    """
    if not lines:
        return text
    idx = text.find(anchor)
    if idx < 0:
        raise RuntimeError(
            f"anchor {anchor!r} not found in serve compose — template stale; "
            "regenerate from templates/policy-generator/docker-compose.serve.yaml.template."
        )
    line_start = text.rfind("\n", 0, idx) + 1
    block = "\n".join(lines) + "\n"
    return text[:line_start] + block + text[line_start:]


def _detect_workspace_dir(repo: Path, fallback: str) -> str:
    """Read docker/docker-compose.headless.yaml and extract `..:/workspace/<dir>`.

    Returns ``<dir>`` if found, else ``fallback``. The headless compose is
    rendered first by env-generator using the project_name resolved from
    pyproject.toml's `[project] name` (or repo dir name if no pyproject), and
    the Dockerfile's WORKDIR uses the same string. Reading from the rendered
    compose is the most direct way to stay consistent.
    """
    headless = repo / "docker" / "docker-compose.headless.yaml"
    if not headless.is_file():
        return fallback
    text = headless.read_text()
    m = re.search(r"^\s*-\s*\.\.:/workspace/([\w.-]+)\s*$", text, re.MULTILINE)
    return m.group(1) if m else fallback


def _load_install_plan(repo: Path) -> dict:
    """Load ``.nautilus/install_plan.json`` if present; else return ``{}``."""
    plan_path = repo / ".nautilus" / "install_plan.json"
    if not plan_path.is_file():
        return {}
    try:
        return json.loads(plan_path.read_text())
    except Exception as e:
        print(f"  warn: could not parse {plan_path}: {e}", file=sys.stderr)
        return {}


def _apply_runtime_mounts_and_env(text: str, plan: dict) -> str:
    """Splice runtime_mounts + runtime_env_vars into the serve compose.

    Mirrors env-generator/render_base.py:_apply_runtime_mounts_and_env so the
    serve compose ends up with the same per-project mounts/envs the headless
    compose received from the install plan (e.g. checkpoint bind mounts,
    `OPENPI_DATA_HOME`, `GIT_LFS_SKIP_SMUDGE`).
    """
    mounts = list((plan or {}).get("runtime_mounts") or [])
    envs = list((plan or {}).get("runtime_env_vars") or [])
    env_lines = [f"      - {e['key']}={e['value']}" for e in envs]
    mount_lines = []
    for m in mounts:
        suffix = ":ro" if m.get("ro") else ""
        mount_lines.append(f"      - {m['host']}:{m['container']}{suffix}")
    text = _insert_above_anchor(text, _COMPOSE_ENV_ANCHOR, env_lines)
    text = _insert_above_anchor(text, _COMPOSE_VOLUME_ANCHOR, mount_lines)
    return text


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
    # Workspace dir slug for `..:/workspace/<dir>` must match the Dockerfile's
    # WORKDIR. env-generator writes that based on pyproject.toml's `[project]
    # name` (falling back to the repo dir), so we read the rendered headless
    # compose to stay in sync — the repo dir name (`slug`) is only the fallback.
    workspace_dir = _detect_workspace_dir(repo, fallback=slug)
    subs = {
        "PROJECT_NAME": slug,
        "SERVICE_NAME": slug,
        "IMAGE_NAME": slug,
        "CONTAINER_NAME": slug.replace("-", "_"),
        "CONTAINER_SUFFIX": container_suffix,
        "WORKSPACE_DIR": workspace_dir,
        "SERVER_SCRIPT_NAME": server_script,
    }
    for k, v in subs.items():
        text = text.replace("{{" + k + "}}", v)
    # Splice install-plan runtime_mounts / runtime_env_vars at the new anchors,
    # then drop the now-empty anchor lines so the rendered file stays clean.
    plan = _load_install_plan(repo)
    text = _apply_runtime_mounts_and_env(text, plan)
    out_path.write_text(text)
    extras = []
    if workspace_dir != slug:
        extras.append(f"workspace_dir={workspace_dir}")
    if plan.get("runtime_mounts") or plan.get("runtime_env_vars"):
        n_m = len(plan.get("runtime_mounts") or [])
        n_e = len(plan.get("runtime_env_vars") or [])
        extras.append(f"injected {n_m} mount(s), {n_e} env var(s) from install_plan.json")
    suffix = f" [{'; '.join(extras)}]" if extras else ""
    print(f"✓ wrote {out_path} (server script: {server_script}){suffix}")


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
    # T13-001: catch _insert_before_anchor's "anchor not found" so the user
    # gets a single-line stderr instead of a 6-frame Python traceback.
    try:
        if not args.compose_only:
            extend_dockerfile(args.repo)
        render_compose(args.repo,
                       server_script=args.server_script,
                       compose_name=args.compose_name)
    except RuntimeError as e:
        print(f"extend_base_for_serve: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

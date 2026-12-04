#!/usr/bin/env python3
"""Lint a rendered docker/ before spending a build on it, and report its names.

A GPU image takes tens of minutes to build. Most of what goes wrong is visible
in the rendered files in under a second: an install step that reaches for the
runtime mount, a baked `COPY . .` that shadows it, a compose default pinned to
somebody's registry account. Checking first turns a 30-minute round trip into
a 1-second one.

It also answers the question that is otherwise guessed. The compose file's
`container_name` is derived from the project name in pyproject.toml, while the
repo directory may be called something else entirely; a smoke test pointed at
the wrong name reports a container that never existed. The authoritative value
is in the rendered compose file, so that is where this reads it from.

Usage:
    python3 check_rendered.py <repo>

Output: one line per finding, then

    container_name: <name>
    image: <tag>

Exit status: 0 when nothing failed, 1 when any check failed, 2 when the repo
or its docker/ directory is not there to check.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib" / "env-generator"))
from repo_deps import pyproject_lists_dependencies  # noqa: E402

COMPOSE = "docker/docker-compose.headless.yaml"
# Their names unless the compose file builds, or the Dockerfile copies, another file.
DOCKERFILE = "docker/Dockerfile"
ENTRYPOINT = "docker/entrypoint.sh"
PLAN = ".nautilus/install_plan.json"

# `COPY . .`, `COPY . /workspace/x`, `COPY ./ /app` -- a baked source tree.
BAKED_COPY = re.compile(r"^\s*COPY\s+(--\S+\s+)*\.\/?\s+\S+\s*$", re.MULTILINE)
# Anchors later skills locate their insertions by.
DOCKERFILE_ANCHORS = ["<<<EXTENSION_INSERT_ABOVE>>>"]
COMPOSE_ANCHORS = ["<<<EXTENSION_ENV_INSERT_ABOVE>>>", "<<<EXTENSION_VOLUME_INSERT_ABOVE>>>"]

INSTALL_KINDS = {"uv_sync", "uv_pip_install", "apt_install", "git_clone", "shell"}


class Report:
    def __init__(self) -> None:
        self.failed = False

    def ok(self, msg: str) -> None:
        print(f"[ok]   {msg}")

    def warn(self, msg: str) -> None:
        print(f"[warn] {msg}")

    def fail(self, msg: str) -> None:
        print(f"[FAIL] {msg}")
        self.failed = True


def load_compose(text: str) -> dict:
    """Parse the compose file, preferring PyYAML and falling back to regex.

    The fallback exists because PyYAML is not guaranteed inside every agent
    image, and this check is worth running even there. It only needs two
    scalar fields, so a line scan is adequate.
    """
    try:
        import yaml  # noqa: PLC0415  -- optional dependency, deliberately local
    except ImportError:
        out: dict = {}
        for key in ("container_name", "image"):
            m = re.search(rf"^\s*{key}:\s*(\S.*?)\s*$", text, re.MULTILINE)
            if m:
                out[key] = m.group(1)
        return out
    try:
        doc = yaml.safe_load(text) or {}
    except yaml.YAMLError as exc:  # malformed compose is itself a finding
        return {"__error__": str(exc).splitlines()[0]}
    services = (doc.get("services") or {}) if isinstance(doc, dict) else {}
    if not isinstance(services, dict) or not services:
        return {"__error__": "no services defined"}
    if len(services) > 1:
        return {"__error__": f"expected one service, found {len(services)}"}
    svc = next(iter(services.values())) or {}
    return {k: v for k, v in svc.items() if k in ("container_name", "image")}


def check_dockerfile(name: str, text: str, r: Report) -> None:
    # One line per instruction. As in docker, comment lines go first.
    text = re.sub(r"^[ \t]*#.*\n", "", text, flags=re.MULTILINE)
    text = re.sub(r"\\[ \t]*\n", " ", text)
    baked = BAKED_COPY.search(text)
    if baked:
        r.fail(
            f"{name}: `{baked.group(0).strip()}` bakes the source into the image. "
            "It shadows the /workspace mount and the editable install stops tracking edits."
        )
    else:
        r.ok(f"{name}: source is not baked in")

    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("RUN ") and "/workspace/" in stripped:
            r.fail(
                f"{name}: build-time step touches the runtime mount -- `{stripped[:70]}`. "
                "/workspace is empty at build time; move it to install_plan post_install_hooks."
            )
            break
    else:
        r.ok(f"{name}: no build step reaches into /workspace")

    # A locked `uv sync --frozen` resolves nothing, so index strategy cannot
    # change its answer. Every other uv line is choosing versions and needs it.
    resolving = [
        ln.strip()
        for ln in text.splitlines()
        if ln.strip().startswith("RUN ")
        and ("uv pip install" in ln or "uv sync" in ln)
        and not ("uv sync" in ln and "--frozen" in ln)
        and "--index-strategy" not in ln
    ]
    if resolving:
        r.warn(
            f"{name}: {len(resolving)} uv line(s) resolve versions without "
            "--index-strategy unsafe-best-match, so uv will treat any extra index as the "
            f"sole source. First: `{resolving[0][:70]}`"
        )

    sync_no_active = [
        ln.strip()
        for ln in text.splitlines()
        if "uv sync" in ln and ln.strip().startswith("RUN ") and "--active" not in ln
    ]
    if sync_no_active:
        r.fail(
            f"{name}: `uv sync` without --active builds /build/.venv instead of "
            f"using /opt/venv. `{sync_no_active[0][:70]}`"
        )


def check_entrypoint(name: str, text: str, r: Report) -> None:
    if not re.search(r'^\s*exec\s+"\$@"', text, re.MULTILINE):
        r.fail(f'{name}: does not end with `exec "$@"`; the container will not take a command')
    else:
        r.ok(f"{name}: execs its arguments")


def check_anchors(name: str, text: str, anchors: list[str], r: Report) -> None:
    missing = [a for a in anchors if a not in text]
    if missing:
        r.fail(f"{name}: insertion anchor(s) removed: {', '.join(missing)}")
    else:
        r.ok(f"{name}: insertion anchors intact")


def check_plan(repo: Path, r: Report) -> None:
    path = repo / PLAN
    if not path.is_file():
        r.warn(
            f"{PLAN}: absent; the Dockerfile fell back to the probe-only heuristic, "
            "which is right for simple repos only"
        )
        return
    try:
        plan = json.loads(path.read_text())
    except json.JSONDecodeError as exc:
        r.fail(f"{PLAN}: not valid JSON -- {exc}")
        return

    steps = plan.get("installation_steps")
    if not isinstance(steps, list) or not steps:
        r.fail(f"{PLAN}: installation_steps is required and must be a non-empty list")
        return

    bad_kind = [s.get("kind") for s in steps if s.get("kind") not in INSTALL_KINDS]
    if bad_kind:
        r.fail(f"{PLAN}: unknown step kind(s) {bad_kind}; the renderer skips them silently")

    workspace_steps = [
        s for s in steps if "/workspace/" in json.dumps(s.get("args") or s.get("cmd") or "")
    ]
    if workspace_steps:
        r.fail(
            f"{PLAN}: {len(workspace_steps)} install step(s) reference /workspace, which is "
            "empty at build time. Move them to post_install_hooks."
        )

    # /build holds only the copied manifests; entrypoint.sh installs the source editable.
    project_build = [
        s
        for s in steps
        if s.get("kind") == "uv_pip_install"
        and any(a == "-e" or a.rstrip("/") == "." or a.startswith((".[", "./["))
                for a in s.get("args") or [])
    ]
    if project_build:
        r.fail(
            f"{PLAN}: a build-time step builds the repo's own package from /build, which "
            "holds only the copied manifests. Install its dependencies instead; "
            "entrypoint.sh installs the source editable."
        )

    # The same rule as the renderer's fallback: uv must read them without building.
    backend_build = not pyproject_lists_dependencies(repo) and any(
        s.get("kind") == "uv_pip_install"
        and any(a.endswith("pyproject.toml") for a in s.get("args") or [])
        for s in steps
    )
    if backend_build:
        r.fail(
            f"{PLAN}: pyproject.toml has no [project] table whose dependencies uv reads without "
            "its build backend, which cannot build from /build. List the declared requirements "
            "as arguments, one PEP 508 string each."
        )

    evidence = plan.get("evidence") or {}
    quotes = (evidence.get("readme_quotes") or []) + (evidence.get("dockerfile_quotes") or [])
    if not quotes and not evidence.get("ambiguities"):
        r.warn(f"{PLAN}: evidence has no quotes and no ambiguities; nothing here is auditable")

    if not (bad_kind or workspace_steps or project_build or backend_build):
        r.ok(f"{PLAN}: {len(steps)} step(s), none build-time-impossible")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("repo", type=Path, help="repo root containing docker/")
    args = ap.parse_args()

    repo = args.repo.resolve()
    if not repo.is_dir():
        print(f"[FAIL] {repo} is not a directory", file=sys.stderr)
        return 2
    if not (repo / "docker").is_dir():
        print(f"[FAIL] {repo}/docker does not exist -- run render_base.py render first",
              file=sys.stderr)
        return 2

    r = Report()

    def read(name: str) -> str | None:
        """Text of `name`, or None after recording that it is missing."""
        path = repo / name
        if not path.is_file():
            r.fail(f"{name}: missing")
            return None
        return path.read_text()

    def named(pattern: str, text: str | None, default: str) -> str:
        m = re.search(pattern, text or "", re.MULTILINE)
        return m[1].strip("'\"") if m else default

    compose_text = read(COMPOSE)
    if compose_text is not None:
        check_anchors(COMPOSE, compose_text, COMPOSE_ANCHORS, r)
    dockerfile = named(r"^\s*dockerfile:\s*(\S+)", compose_text, DOCKERFILE)
    text = read(dockerfile)
    if text is not None:
        check_dockerfile(dockerfile, text, r)
        check_anchors(dockerfile, text, DOCKERFILE_ANCHORS, r)
    entrypoint = named(r"^COPY\s+(\S+)\s+/usr/local/bin/entrypoint\.sh", text, ENTRYPOINT)
    text = read(entrypoint)
    if text is not None:
        check_entrypoint(entrypoint, text, r)

    check_plan(repo, r)

    container_name, image, default = "", "", ""
    if compose_text is not None:
        svc = load_compose(compose_text)
        if svc.get("__error__"):
            r.fail(f"{COMPOSE}: {svc['__error__']}")
        image = str(svc.get("image") or "")
        m = re.match(r"^\$\{IMAGE:-\s*(.+?)\s*\}$", image)
        default = m.group(1) if m else image
        container_name = str(svc.get("container_name") or "")
        if not container_name:
            r.fail(f"{COMPOSE}: no container_name; the smoke test has nothing to attach to")
        if not image:
            r.fail(f"{COMPOSE}: no image field")
        elif "/" in default:
            r.fail(
                f"{COMPOSE}: default image tag `{image}` names a registry account. "
                "A from-scratch build must default to a local tag; opt into a published "
                "image per run by setting IMAGE, not by editing the default."
            )
        else:
            r.ok(f"{COMPOSE}: image default is local")

    # docker/.env overrides the default only if the compose file reads ${IMAGE}.
    resolved = default
    env_file = repo / "docker/.env"
    if re.search(r"\$\{?IMAGE\b", image) and env_file.is_file():
        m = re.search(r"^IMAGE=(\S+)\s*$", env_file.read_text(), re.MULTILINE)
        if m:
            resolved = m.group(1)

    print()
    print(f"container_name: {container_name}")
    print(f"image: {resolved}")
    return 1 if r.failed else 0


if __name__ == "__main__":
    sys.exit(main())

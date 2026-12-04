#!/usr/bin/env python3
"""Render docker/ scaffolding for a Python + uv project (GPU-only).

Subcommands:
    probe <repo>      Write <repo>/.nautilus/probe.json. Do not render.
    render <repo>     Read probe.json + optional install_plan.json. Write docker/.

Detects Python version, CUDA (from torch+cuXXX), and C++-extension packages,
then builds an nvidia/cuda base image. CPU-only projects are not supported.
Installs with uv only. Refuses a conda/poetry/pipenv setup that has no
pyproject.toml / uv.lock / requirements.txt / setup.py. Without any of these
files, `render` needs the install steps of install_plan.json.
"""
from __future__ import annotations

import argparse
import difflib
import json
import os
import re
import shlex
import stat
import sys
from dataclasses import dataclass
from pathlib import Path

from repo_deps import (dependency_texts, plan_commands, pyproject_lists_dependencies,
                       read_install_plan_json)

try:
    import tomllib
except ImportError:  # Python < 3.11
    tomllib = None

DEFAULT_PYTHON = "3.10"
DEFAULT_CUDA = "11.8"
DEFAULT_UBUNTU = "22.04"

# Smallest NVIDIA driver major that supports a given CUDA toolkit (forward-compat).
# Source: https://docs.nvidia.com/cuda/cuda-toolkit-release-notes/
DRIVER_TO_CUDA_MAX = {
    525: "12.0",
    535: "12.2",
    545: "12.3",
    550: "12.4",
    555: "12.5",
    560: "12.6",
    570: "12.8",
    580: "13.0",
}

# Static fallback for offline / rate-limited environments. Auto-discovery via
# Docker Hub API (_query_docker_hub_tags) is the primary path. Format:
#   cuda_minor → (full_patch, cudnn_token, default_ubuntu)
KNOWN_CUDA_TAGS = {
    "11.7": ("11.7.1", "cudnn8", "20.04"),
    "11.8": ("11.8.0", "cudnn8", "22.04"),
    "12.1": ("12.1.1", "cudnn8", "22.04"),
    "12.4": ("12.4.1", "cudnn",  "22.04"),
    "12.8": ("12.8.0", "cudnn",  "22.04"),
}

# Docker Hub API for nvidia/cuda tag discovery.
_HUB_API = "https://hub.docker.com/v2/repositories/nvidia/cuda/tags/"
_CACHE_DIR = Path.home() / ".cache" / "nautilus"
_CACHE_TTL_S = 30 * 24 * 3600  # 30 days

PLUGIN_ROOT = Path(__file__).resolve().parents[2]  # lib/env-generator/ -> lib/ -> plugin root
TEMPLATES_DIR = PLUGIN_ROOT / "skills" / "dockerize-repo" / "assets"
if not TEMPLATES_DIR.is_dir():
    raise SystemExit(f"render_base.py: templates directory not found: {TEMPLATES_DIR}")

# (template, output, text that every render of it contains and that marks the file as ours)
TEMPLATE_FILES = [
    ("Dockerfile.template", "Dockerfile", "(uv-managed Python environment)"),
    ("entrypoint.sh.template", "entrypoint.sh", "/tmp/entrypoint_done"),
    ("check_prereqs.sh.template", "check_prereqs.sh",
     "# Check host prerequisites for this project's Docker environment."),
    ("docker-compose.headless.yaml.template", "docker-compose.headless.yaml",
     "# Headless mode: no GUI, for training / serving / testing."),
    ("docker-compose.x11.yaml.template", "docker-compose.x11.yaml",
     "# X11 mode: supports GUI display ("),
]
ISAACGYM_SETUP = ("setup.sh.isaacgym.template", "setup.sh", "# One-shot IsaacGym setup for ")
VULKAN_FILES = ("nvidia_icd.json", "nvidia_layers.json")

# Only the rendered files name these, so one that the repo already ships under the
# same name stays, and ours is written as `nautilus.<name>`.
RENAMEABLE = ("Dockerfile", "entrypoint.sh", *VULKAN_FILES)

EXECUTABLE_FILES = {"entrypoint.sh", "check_prereqs.sh", "setup.sh"}

FORBIDDEN = {
    "environment.yml": "conda",
    "environment.yaml": "conda",
    "Pipfile": "pipenv",
    "Pipfile.lock": "pipenv",
    "poetry.lock": "poetry",
}


@dataclass
class Probe:
    project_name: str = ""
    package_name: str = ""  # the repo's own name; --project-name leaves it alone
    python_version: str = DEFAULT_PYTHON
    cuda_version: str = DEFAULT_CUDA
    cudnn_version: str = "cudnn8"
    cuda_variant: str = "runtime"
    ubuntu_version: str = DEFAULT_UBUNTU
    has_uv_lock: bool = False
    has_pyproject: bool = False
    has_setup_py: bool = False
    has_requirements: bool = False
    pyproject_lists_dependencies: bool = False  # readable by uv without building
    # Repo "quirks" that require the renderer or the install plan to inject
    # specific install steps. Possible values:
    #   has_flash_attn         — needs --no-build-isolation + devel base
    #   needs_render_libs      — MuJoCo/robosuite needs libegl/libosmesa
    #   needs_setuptools_pin   — sapien/mujoco-py/robosuite/rl-games/isaacgym (pkg_resources users)
    #   needs_devel_base       — derived (cuda_variant == "devel")
    #   needs_vulkan_icd       — sapien/mani_skill (renderer copies NVIDIA Vulkan ICD JSONs)
    #   needs_torch_cuda_arch  — derived from needs_devel_base; sets TORCH_CUDA_ARCH_LIST
    #   is_isaacgym            — IsaacGym repo; renderer overrides Python+CUDA, adds setup.sh + sibling mount
    #   has_third_party_sim    — informational; the plan should consider runtime_mounts
    #   is_jax_repo            — smoke tier 1 probes jax instead of torch
    quirks: list = None  # populated by probe_repo to list[str]
    quirk_sources: dict = None  # {quirk: ["<file>: <text that triggered it>", ...]}
    torch_cuda_detected: bool = False
    cuda_source: str = "default"  # "default" | "torch-pin" | "host-driver" | "override"
    cuda_tag_source: str = ""     # "hub-api" | "static-table" | "synthesized"
    readme_path: str = ""              # repo-relative path to primary README, "" if absent
    markdown_files: list = None        # repo-relative paths of all .md/.rst files (excluding vendored)
    # Dockerfiles the repo ships (not ones nautilus rendered): install evidence
    # for the plan — apt packages, torch index URLs, third-party clones.
    existing_dockerfiles: list = None


_DEVEL_BASE = r"flash[-_]attn|\bapex\b|mamba[-_]ssm"
QUIRK_PATTERNS = {
    "has_flash_attn": r"flash[-_]attn",
    "needs_render_libs": r"mujoco|robosuite|gymnasium|panda3d",
    # pkg_resources users break with setuptools>=81
    "needs_setuptools_pin": r"\bsapien\b|mujoco.?py|robosuite|rl.?games|isaacgym",
    "needs_devel_base": _DEVEL_BASE,
    # CUDA C++ extension builds need TORCH_CUDA_ARCH_LIST so PyTorch builds for
    # the right SM.
    "needs_torch_cuda_arch": _DEVEL_BASE,
    # JAX-primary repos (e.g. loco-mujoco) often carry a CPU-only torch as a
    # peripheral dep, so smoke tier 1 must probe jax instead. flax / optax exist
    # only for JAX users; "jax and no torch" is added below.
    "is_jax_repo": r"\bflax\b|\boptax\b",
    # SAPIEN-family Vulkan rendering — needs NVIDIA ICD JSONs + libvulkan apt deps.
    "needs_vulkan_icd": r"\bsapien\b|mani.?skill",
    # IsaacGym Preview 4: closed-source sibling-mounted dep that locks the env stack.
    "is_isaacgym": r"\bisaacgym\b",
    # Third-party sim pinned via @rev (robosuite@v1.5.2, coppeliasim@..., etc.) —
    # informational only; this dep may need a runtime_mount rather than a
    # build-time clone.
    "has_third_party_sim": r"(robosuite|gymnasium-robotics|coppeliasim|robocasa)\s*@\s*[\w.]+",
}


def _find_quirks(repo: Path) -> dict[str, list[str]]:
    """{quirk: ["<file>: <matched text>", ...]}, from the dependency files and the plan."""
    texts = {**dependency_texts(repo), "install_plan.json": plan_commands(repo)}

    def matches(pattern: str) -> list[str]:
        return sorted({f"{name}: {m[0]}" for name, text in texts.items()
                       for m in re.finditer(pattern, text, re.IGNORECASE)})

    found = {quirk: matches(pattern) for quirk, pattern in QUIRK_PATTERNS.items()}
    if not found["is_jax_repo"] and not matches(r"\btorch\b|\bpytorch\b"):
        found["is_jax_repo"] = matches(r"\bjax\b|\bjaxlib\b")
    if found["is_isaacgym"]:
        # IsaacGym ships pre-built wheels, no C++ ext build.
        found["needs_devel_base"] = found["needs_torch_cuda_arch"] = []
    return {quirk: sources for quirk, sources in found.items() if sources}


def _parse_python_version(text: str) -> str | None:
    m = re.search(r"(?:requires-python|python_requires)\s*=\s*['\"]?\s*>=?\s*(\d+\.\d+)", text)
    return m.group(1) if m else None


def _detect_host_driver_cuda_max() -> str | None:
    """Probe host ``nvidia-smi`` to map driver → CUDA toolkit upper bound.

    Returns ``None`` if nvidia-smi is missing, errors, or returns nothing parseable
    (e.g. CPU-only render host). Caller should fall back to ``DEFAULT_CUDA``.
    """
    import subprocess
    try:
        out = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=driver_version", "--format=csv,noheader"],
            stderr=subprocess.DEVNULL, timeout=5,
        ).decode().strip().splitlines()
        if not out:
            return None
        major = int(out[0].split(".")[0])
    except Exception:
        return None
    eligible = [v for k, v in sorted(DRIVER_TO_CUDA_MAX.items()) if k <= major]
    return eligible[-1] if eligible else None


def _parse_cuda_version(text: str) -> str | None:
    m = re.search(r"\+cu(\d{2,3})", text)
    if not m:
        return None
    raw = m.group(1)
    if len(raw) == 3:
        return f"{raw[0:2]}.{raw[2]}"
    if len(raw) == 2:
        return f"{raw[0]}.{raw[1]}"
    return None


def _find_markdown_files(repo: Path, max_files: int = 200) -> tuple[str, list[str]]:
    """Discover all markdown files under repo (relative paths), pick a primary README.

    Skips vendored / build / cache directories where docs are usually irrelevant noise.
    """
    SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv",
                 "dist", "build", ".tox", "third_party", "third-party", "vendor",
                 ".pytest_cache", ".mypy_cache", ".ruff_cache", "site-packages",
                 ".nautilus"}
    SUFFIXES = {".md", ".rst"}
    found: list[str] = []
    for path in repo.rglob("*"):
        if len(found) >= max_files:
            break
        try:
            _is_file = path.is_file()
        except (PermissionError, OSError):
            continue
        if not _is_file or path.suffix.lower() not in SUFFIXES:
            continue
        if any(part in SKIP_DIRS for part in path.relative_to(repo).parts):
            continue
        found.append(str(path.relative_to(repo)).replace("\\", "/"))
    found.sort()

    readme = ""
    for cand in ("README.md", "README.rst", "README.MD", "Readme.md", "readme.md", "README"):
        if (repo / cand).is_file():
            readme = cand
            break
    if not readme and found:
        for f in found:
            if "/" not in f:
                readme = f
                break
    return readme, found


def _find_existing_dockerfiles(repo: Path) -> list[str]:
    """Return repo-relative paths of pre-existing Dockerfiles shipped by the repo.

    Searches a small set of conventional locations (root, ``docker/``,
    ``.devcontainer/``) — not a full rglob — because Dockerfiles vendored deep
    inside subprojects are usually irrelevant to the top-level env. Skips files
    whose first 5 lines look nautilus-generated (so re-runs after `--force`
    don't loop our own output back as evidence).
    """
    candidates: list[Path] = []
    for pat in ("Dockerfile", "Dockerfile.*", "*.Dockerfile"):
        candidates.extend(sorted(repo.glob(pat)))
        candidates.extend(sorted((repo / "docker").glob(pat)))
    devcontainer = repo / ".devcontainer" / "Dockerfile"
    if devcontainer.is_file():
        candidates.append(devcontainer)

    out: list[str] = []
    seen: set[str] = set()
    for p in candidates:
        if not p.is_file():
            continue
        rel = str(p.relative_to(repo)).replace("\\", "/")
        if rel in seen:
            continue
        # Skip files that look nautilus-generated — match the comment our
        # Dockerfile.template ships with.
        try:
            head = "".join(p.open().readlines()[:5])
        except OSError:
            continue
        if "uv-managed Python environment" in head:
            continue
        seen.add(rel)
        out.append(rel)
    return out


def probe_repo(repo: Path) -> Probe:
    p = Probe()
    p.markdown_files = []
    p.existing_dockerfiles = []
    p.project_name = repo.resolve().name
    p.has_pyproject = (repo / "pyproject.toml").is_file()
    p.has_uv_lock = (repo / "uv.lock").is_file()
    p.has_setup_py = (repo / "setup.py").is_file()
    p.has_requirements = (repo / "requirements.txt").is_file()
    p.pyproject_lists_dependencies = pyproject_lists_dependencies(repo)
    p.readme_path, p.markdown_files = _find_markdown_files(repo)
    p.existing_dockerfiles = _find_existing_dockerfiles(repo)

    if p.has_pyproject and tomllib is not None:
        try:
            data = tomllib.loads((repo / "pyproject.toml").read_text())
            name = data.get("project", {}).get("name")
            if name:
                p.project_name = str(name)
        except Exception:
            pass
    p.package_name = p.project_name

    dep_text = "\n".join(dependency_texts(repo).values())

    py = _parse_python_version(dep_text)
    if py:
        p.python_version = py

    cuda = _parse_cuda_version(dep_text)
    if cuda:
        p.cuda_version = cuda
        p.torch_cuda_detected = True
        p.cuda_source = "torch-pin"
    else:
        host_max = _detect_host_driver_cuda_max()
        if host_max is not None:
            p.cuda_version = host_max
            p.cuda_source = "host-driver"

    try:
        major = int(p.cuda_version.split(".")[0])
        p.cudnn_version = "cudnn9" if major >= 12 else "cudnn8"
    except (ValueError, IndexError):
        p.cudnn_version = "cudnn8"

    p.quirk_sources = _find_quirks(repo)
    p.quirks = list(p.quirk_sources)
    if "needs_devel_base" in p.quirks:
        p.cuda_variant = "devel"
    if "is_isaacgym" in p.quirks:
        # IsaacGym Preview 4 requires this exact stack — override anything we
        # detected from pyproject. CLI overrides (--python / --cuda) still win.
        p.python_version = "3.8"
        p.cuda_version = "11.8"
        p.cuda_source = "override"
        p.cudnn_version = "cudnn8"
        p.cuda_variant = "runtime"
        p.ubuntu_version = "20.04"

    return p


def write_probe_json(p: Probe, repo: Path) -> Path:
    """Persist the Probe to <repo>/.nautilus/probe.json as the single source of truth.

    Downstream consumers (the dockerize-repo, package-benchmark and serve-policy
    skills) must read THIS file rather than re-scanning dep files. It is a
    session working file: a packaged repo commits `.nautilus/benchmark-spec.json`
    and nothing else from that directory.
    """
    out_dir = repo / ".nautilus"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / "probe.json"
    payload = {
        "project_name": p.project_name,
        "package_name": p.package_name,
        "python_version": p.python_version,
        "cuda_version": p.cuda_version,
        "cudnn_version": p.cudnn_version,
        "cuda_variant": p.cuda_variant,
        "ubuntu_version": p.ubuntu_version,
        "has_uv_lock": p.has_uv_lock,
        "has_pyproject": p.has_pyproject,
        "has_setup_py": p.has_setup_py,
        "has_requirements": p.has_requirements,
        "pyproject_lists_dependencies": p.pyproject_lists_dependencies,
        "quirks": list(p.quirks or []),
        "quirk_sources": dict(p.quirk_sources or {}),
        "torch_cuda_detected": p.torch_cuda_detected,
        "cuda_source": p.cuda_source,
        "cuda_tag_source": p.cuda_tag_source,
        "readme_path": p.readme_path,
        "markdown_files": list(p.markdown_files or []),
        "existing_dockerfiles": list(p.existing_dockerfiles or []),
    }
    out.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
    return out


def read_probe_json(repo: Path) -> dict | None:
    """Load <repo>/.nautilus/probe.json if present; return None if absent or unreadable."""
    p = repo / ".nautilus" / "probe.json"
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return None


def _probe_from_dict(d: dict) -> Probe:
    """Reconstruct Probe from probe.json (used by `render` subcommand)."""
    p = Probe()
    for fld in (
        "project_name", "package_name", "python_version", "cuda_version", "cudnn_version",
        "cuda_variant", "ubuntu_version", "has_uv_lock", "has_pyproject",
        "has_setup_py", "has_requirements", "pyproject_lists_dependencies",
        "torch_cuda_detected", "cuda_source",
        "cuda_tag_source", "readme_path",
    ):
        if fld in d:
            setattr(p, fld, d[fld])
    p.quirks = list(d.get("quirks") or [])
    p.quirk_sources = dict(d.get("quirk_sources") or {})
    p.markdown_files = list(d.get("markdown_files") or [])
    p.existing_dockerfiles = list(d.get("existing_dockerfiles") or [])
    return p


def check_forbidden(repo: Path) -> list[str]:
    return [f"{f} ({tool})" for f, tool in FORBIDDEN.items() if (repo / f).is_file()]


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9-]+", "-", name.lower()).strip("-") or "app"


_TAG_PATTERN = re.compile(
    r"^(?P<patch>\d+\.\d+\.\d+)-(?P<cudnn>cudnn\d?)-"
    r"(?P<variant>runtime|devel)-ubuntu(?P<ubuntu>\d+\.\d+)$"
)


def _query_docker_hub_tags(cuda_minor: str, timeout: float = 10.0) -> list[str]:
    """Fetch all ``nvidia/cuda`` tags whose name starts with ``<cuda_minor>.``.

    Cached at ``~/.cache/nautilus/cuda_tags_<minor>.json`` for 30 days.
    Raises on network failure — caller is expected to fall back.
    """
    import time
    import urllib.request

    _CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_path = _CACHE_DIR / f"cuda_tags_{cuda_minor}.json"
    if cache_path.is_file() and time.time() - cache_path.stat().st_mtime < _CACHE_TTL_S:
        try:
            return json.loads(cache_path.read_text())
        except Exception:
            pass
    tags: list[str] = []
    url = f"{_HUB_API}?page_size=100&name={cuda_minor}"
    while url:
        req = urllib.request.Request(url, headers={"User-Agent": "nautilus-render/1.0"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode())
        tags.extend(t["name"] for t in data.get("results", []))
        url = data.get("next")
    cache_path.write_text(json.dumps(tags))
    return tags


def _resolve_cuda_tag(cuda_minor: str, variant: str, ubuntu: str) -> tuple[str, str]:
    """Resolve ``cuda_minor`` → (full_tag, source).

    source ∈ {"hub-api", "static-table", "synthesized"}.
    """
    try:
        tags = _query_docker_hub_tags(cuda_minor)
    except Exception:
        tags = []
    if tags:
        cudnn_rank = {"cudnn": 2, "cudnn9": 1, "cudnn8": 0}
        candidates = []
        for t in tags:
            m = _TAG_PATTERN.match(t)
            if (
                m
                and m["patch"].startswith(f"{cuda_minor}.")
                and m["variant"] == variant
                and m["ubuntu"] == ubuntu
            ):
                candidates.append((m["patch"], cudnn_rank.get(m["cudnn"], -1), t))
        if candidates:
            candidates.sort(reverse=True)
            return candidates[0][2], "hub-api"
    if cuda_minor in KNOWN_CUDA_TAGS:
        patch, cudnn, default_ub = KNOWN_CUDA_TAGS[cuda_minor]
        ub = ubuntu if ubuntu and ubuntu != DEFAULT_UBUNTU else default_ub
        return f"{patch}-{cudnn}-{variant}-ubuntu{ub}", "static-table"
    return f"{cuda_minor}.0-cudnn8-{variant}-ubuntu{ubuntu}", "synthesized"


def _compute_base_image(p: Probe) -> str:
    tag, source = _resolve_cuda_tag(p.cuda_version, p.cuda_variant, p.ubuntu_version)
    p.cuda_tag_source = source
    return f"nvidia/cuda:{tag}"


# ============================================================================
# Install-block rendering
# ============================================================================

def _fallback_install_block(p: Probe) -> str:
    """Emit the install block from the probe alone (no install_plan).

    `uv sync --frozen` with a uv.lock, else the dependencies pyproject.toml
    lists, if uv can read them without building, else requirements.txt; never
    the project itself: /build holds only the manifests.
    Honours the `needs_setuptools_pin` quirk.
    """
    lines: list[str] = []
    quirks = set(p.quirks or [])

    if "needs_setuptools_pin" in quirks:
        lines.append(
            '# pin setuptools<81 — sapien/robosuite/etc import pkg_resources '
            'which setuptools>=81 removed.'
        )
        lines.append(
            'RUN uv pip install "setuptools>=62.3,<81" --index-strategy unsafe-best-match'
        )

    if p.has_uv_lock:
        lines.append("# --- Option A: uv.lock exists (preferred) ---")
        lines.append("WORKDIR /build")
        lines.append("COPY pyproject.toml uv.lock ./")
        lines.append("# If workspace members exist, copy their pyproject.toml too:")
        lines.append("# COPY packages/<pkg>/pyproject.toml packages/<pkg>/")
        lines.append(
            "RUN uv sync --frozen --no-install-project --active --index-strategy unsafe-best-match"
        )
    elif p.pyproject_lists_dependencies and p.has_setup_py:
        lines.append(
            "# --- Option C: pyproject.toml / setup.py (no lockfile — deps resolved at build time) ---"
        )
        lines.append("WORKDIR /build")
        lines.append("COPY pyproject.toml setup.py ./")
        lines.append("RUN uv pip install -r pyproject.toml --index-strategy unsafe-best-match")
    elif p.pyproject_lists_dependencies:
        lines.append("# --- Option C: pyproject.toml without lock (less reproducible) ---")
        lines.append("WORKDIR /build")
        lines.append("COPY pyproject.toml ./")
        lines.append("RUN uv pip install -r pyproject.toml --index-strategy unsafe-best-match")
    elif p.has_requirements:
        lines.append("# --- Option C': requirements.txt only ---")
        lines.append("WORKDIR /build")
        lines.append("COPY requirements.txt ./")
        lines.append(
            "RUN uv pip install -r requirements.txt --index-strategy unsafe-best-match"
        )

    return "\n".join(lines)


def _plan_install_block(plan: dict, p: Probe) -> str:
    """Render install block from InstallationPlan + probe quirks.

    See skills/dockerize-repo/references/install-plan.md for the schema.
    """
    lines: list[str] = []
    system_apt = set(plan.get("system_apt_packages") or [])

    # When any uv-driven step is present, set up a build context so uv has
    # pyproject.toml / uv.lock / requirements.txt to read. Only COPY files
    # we know exist (probe checked) so Dockerfile doesn't fail at COPY.
    needs_build_dir = any(
        step.get("kind") in ("uv_sync", "uv_pip_install")
        for step in plan.get("installation_steps") or []
    )
    if needs_build_dir:
        copy_args: list[str] = []
        if p.has_pyproject:
            copy_args.append("pyproject.toml")
        if p.has_uv_lock:
            copy_args.append("uv.lock")
        if p.has_requirements:
            copy_args.append("requirements.txt")
        if p.has_setup_py:
            copy_args.append("setup.py")
        if copy_args:
            lines.append("WORKDIR /build")
            lines.append(f"COPY {' '.join(copy_args)} ./")

    # third_party_clones rendered before installation_steps so installs can
    # reference /opt/third_party/X paths.
    for clone in plan.get("third_party_clones") or []:
        url = clone["url"]
        dest = clone["dest"]
        commit = clone.get("commit")
        # Plan content comes from an untrusted repo: quote url/dest/commit, as
        # the `git_clone` step does. `post_clone` is a shell command by
        # contract (like the `shell` step) and stays verbatim.
        if commit:
            lines.append(
                f"RUN git clone {shlex.quote(url)} {shlex.quote(dest)} "
                f"&& (cd {shlex.quote(dest)} && git checkout {shlex.quote(commit)})"
            )
        else:
            lines.append(f"RUN git clone {shlex.quote(url)} {shlex.quote(dest)}")
        if clone.get("post_clone"):
            lines.append(f"RUN {clone['post_clone']}")

    for step in plan.get("installation_steps") or []:
        kind = step.get("kind")
        if kind == "uv_sync":
            # --active: write into /opt/venv, not a nested /build/.venv that
            # no later layer sees (torch imports then fail at smoke tier 1).
            step_args = list(step.get("args") or [])
            if "--active" not in step_args:
                step_args.insert(0, "--active")
            # uv's default first-index-wins turns mixed PyPI + CUDA-index pins
            # into "not found"; a no-op under --frozen.
            if "--index-strategy" not in step_args:
                step_args += ["--index-strategy", "unsafe-best-match"]
            args = " ".join(shlex.quote(a) for a in step_args)
            lines.append(f"RUN uv sync {args}".rstrip())
        elif kind == "uv_pip_install":
            # shlex.quote each arg so values like `setuptools>=62.3,<81` aren't
            # mangled by /bin/sh treating `<` as input redirection.
            args = " ".join(shlex.quote(a) for a in (step.get("args") or []))
            if args:
                lines.append(
                    f"RUN uv pip install {args} --index-strategy unsafe-best-match"
                )
        elif kind == "apt_install":
            pkgs = [pk for pk in (step.get("pkgs") or []) if pk not in system_apt]
            if not pkgs:
                continue
            pkgs_str = " ".join(shlex.quote(p) for p in pkgs)
            lines.append(
                f"RUN apt-get update && apt-get install -y {pkgs_str} && rm -rf /var/lib/apt/lists/*"
            )
        elif kind == "git_clone":
            url = step["url"]
            dest = step["dest"]
            commit = step.get("commit")
            if commit:
                lines.append(
                    f"RUN git clone {shlex.quote(url)} {shlex.quote(dest)} "
                    f"&& (cd {shlex.quote(dest)} && git checkout {shlex.quote(commit)})"
                )
            else:
                lines.append(f"RUN git clone {shlex.quote(url)} {shlex.quote(dest)}")
        elif kind == "shell":
            # `cmd` is intentionally passed through unquoted — author owns its shell semantics.
            lines.append(f"RUN {step['cmd']}")
        else:
            lines.append(f"# WARNING: unknown InstallStep kind {kind!r} — skipped")

    if not lines:
        return _fallback_install_block(p)
    return "\n".join(lines)


def _render_install_block(plan: dict | None, p: Probe) -> str:
    if plan is None:
        return _fallback_install_block(p)
    return _plan_install_block(plan, p)


def _render_post_install_hook(plan: dict | None) -> str:
    """Emit the entrypoint.sh first-run hook block.

    Wraps post_install_hooks[when=first_run] in a sentinel guard and appends
    every-run hooks unconditionally. Returns empty string when plan is absent
    or has no hooks (template's {{POST_INSTALL_HOOK}} resolves to nothing).
    """
    if plan is None:
        return ""
    hooks = plan.get("post_install_hooks") or []
    if not hooks:
        return ""

    first_run = [h["cmd"] for h in hooks if h.get("when", "first_run") == "first_run"]
    every_run = [h["cmd"] for h in hooks if h.get("when") == "every_run"]

    parts: list[str] = []
    if first_run:
        parts.append('if [ ! -f /tmp/.nautilus.first-run ]; then')
        for cmd in first_run:
            parts.append(f"    {cmd}")
        parts.append("    touch /tmp/.nautilus.first-run")
        parts.append("fi")
    for cmd in every_run:
        parts.append(cmd)
    return "\n".join(parts)


# ============================================================================
# Template rendering
# ============================================================================

DEFAULT_ISAACGYM_COMMUNITY_IMAGE = "uvarc/isaacgym:1.0.preview4-cuda11"


def _render_vulkan_block(p: Probe) -> str:
    """Apt + ICD-JSON COPY block. Empty when needs_vulkan_icd quirk is absent.

    The wide apt list (mesa-vulkan-drivers, libegl1, libosmesa6, ...) lets the
    NVIDIA ICD's vk_icdNegotiateLoaderICDInterfaceVersion succeed against
    Ubuntu 22.04 vulkan-loader 1.3.204 with host driver 570+. Verified:
    ManiSkill3 + SAPIEN 3.0.x on cuda:12.8-runtime + driver 570.211.01.
    """
    if "needs_vulkan_icd" not in (p.quirks or []):
        return ""
    return (
        "# -----------------------------------------------------------------------------\n"
        "# Vulkan ICD: SAPIEN/ManiSkill family\n"
        "# -----------------------------------------------------------------------------\n"
        "RUN apt-get update && apt-get install -y --no-install-recommends \\\n"
        "    libvulkan1 vulkan-tools libvulkan-dev mesa-vulkan-drivers \\\n"
        "    libegl1 libegl-mesa0 libosmesa6 \\\n"
        "    libjpeg-dev libpng-dev xvfb \\\n"
        "    libxrandr2 libxcursor1 libxdamage1 libxi6 libxtst6 \\\n"
        " && rm -rf /var/lib/apt/lists/*\n"
        "COPY docker/nvidia_icd.json /usr/share/vulkan/icd.d/nvidia_icd.json\n"
        "COPY docker/nvidia_layers.json /etc/vulkan/implicit_layer.d/nvidia_layers.json"
    )


def _render_torch_cuda_arch_block(p: Probe) -> str:
    """ENV TORCH_CUDA_ARCH_LIST + CUDA_HOME. Empty when quirk absent.

    Triggered by needs_torch_cuda_arch (auto-set when needs_devel_base fires).
    Without this, JIT-compiled CUDA extensions (curobo / flash-attn / mamba-ssm)
    fall back to the runtime card's compute capability and may emit warnings or
    fail when re-deployed on a different SM.
    """
    if "needs_torch_cuda_arch" not in (p.quirks or []):
        return ""
    return (
        "# CUDA C++ extension build environment (auto-set when devel base detected)\n"
        "ENV CUDA_HOME=/usr/local/cuda\n"
        'ENV TORCH_CUDA_ARCH_LIST="7.0;7.5;8.0;8.6;8.9;9.0+PTX"'
    )


def render_file(template_text: str, p: Probe, plan: dict | None = None) -> str:
    text = template_text

    slug = _slug(p.project_name)
    # Python import name: the repo's package name with `-` → `_`. Used by install.md
    # for the editable-install sanity check and by setup.sh for the post-up smoke.
    import_name = re.sub(
        r"[^A-Za-z0-9]+", "_", p.package_name or p.project_name
    ).strip("_") or slug.replace("-", "_")

    # Plan-driven slots (no-op if template lacks the placeholder)
    install_block = _render_install_block(plan, p)
    post_install_hook = _render_post_install_hook(plan)

    # system_apt_packages minus the base set Dockerfile.template already installs.
    _DOCKERFILE_BASE_APT_PKGS = frozenset({
        "curl", "wget", "tar", "procps", "bzip2", "ca-certificates",
        "git", "build-essential", "cmake", "unzip", "tmux",
        "ffmpeg", "libgl1-mesa-glx", "libglib2.0-0",
    })
    extra_apt_pkgs = []
    if plan and plan.get("system_apt_packages"):
        extra_apt_pkgs.extend(
            shlex.quote(pkg) for pkg in plan["system_apt_packages"]
            if pkg not in _DOCKERFILE_BASE_APT_PKGS
        )

    replacements = {
        "{{PROJECT_NAME}}": slug,
        "{{PYTHON_IMPORT_NAME}}": import_name,
        "{{BASE_IMAGE}}": _compute_base_image(p),
        "{{PYTHON_VERSION}}": p.python_version,
        "{{SERVICE_NAME}}": slug,
        "{{IMAGE_NAME}}": slug,
        "{{CONTAINER_NAME}}": slug,
        "{{EXTRA_APT_PACKAGES}}": " ".join(extra_apt_pkgs),
        "{{INSTALL_BLOCK}}": install_block,
        "{{POST_INSTALL_HOOK}}": post_install_hook,
        "{{VULKAN_BLOCK}}": _render_vulkan_block(p),
        "{{TORCH_CUDA_ARCH_BLOCK}}": _render_torch_cuda_arch_block(p),
        "{{ISAACGYM_COMMUNITY_IMAGE}}": DEFAULT_ISAACGYM_COMMUNITY_IMAGE,
    }
    for k, v in replacements.items():
        text = text.replace(k, v)
    return text


def find_unresolved(text: str) -> list[str]:
    return sorted(set(re.findall(r"\{\{[#/]?[A-Z_][A-Z0-9_]*\}\}", text)))


_COMPOSE_ENV_ANCHOR = "# <<<EXTENSION_ENV_INSERT_ABOVE>>>"
_COMPOSE_VOLUME_ANCHOR = "# <<<EXTENSION_VOLUME_INSERT_ABOVE>>>"


def _insert_above_anchor(text: str, anchor: str, lines: list[str]) -> str:
    """Insert lines (each indented by caller) immediately above an anchor comment.

    Inserts at the *start of the anchor's line* — the anchor's own leading
    whitespace stays attached to the anchor, and the inserted lines bring their
    own indent. No-op if anchor not present or lines empty.
    """
    if not lines or anchor not in text:
        return text
    idx = text.index(anchor)
    # Walk back to the previous newline so the anchor's indent stays with it.
    line_start = text.rfind("\n", 0, idx) + 1  # +1 to step past the \n itself
    block = "\n".join(lines) + "\n"
    return text[:line_start] + block + text[line_start:]


def _apply_runtime_mounts_and_env(text: str, p: Probe, plan: dict | None) -> str:
    """Insert runtime mounts and env vars into compose yaml.

    Sources, in order:
    1. ``plan.runtime_mounts`` / ``plan.runtime_env_vars`` (agent-curated)
    2. Quirk-driven defaults (e.g. ``is_isaacgym`` ⇒ sibling mount on
       ``../../isaacgym:/workspace/isaacgym``). Quirk defaults are skipped if
       the plan already declares an equivalent mount/env (host or key match).
    """
    quirks = set(p.quirks or [])
    plan_mounts = list((plan or {}).get("runtime_mounts") or [])
    plan_envs = list((plan or {}).get("runtime_env_vars") or [])

    # Quirk-driven defaults
    if "is_isaacgym" in quirks:
        if not any(m.get("host") == "../../isaacgym" for m in plan_mounts):
            plan_mounts.append({
                "host": "../../isaacgym",
                "container": "/workspace/isaacgym",
                "ro": False,
                "evidence": "auto: is_isaacgym quirk",
            })

    # A plan entry replaces the rendered default with the same key.
    for e in plan_envs:
        text = re.sub(rf"^[ \t]*- {re.escape(e['key'])}=.*\n", "", text, flags=re.MULTILINE)
    env_lines = [f"      - {e['key']}={e['value']}" for e in plan_envs]
    mount_lines = []
    for m in plan_mounts:
        suffix = ":ro" if m.get("ro") else ""
        mount_lines.append(f"      - {m['host']}:{m['container']}{suffix}")

    text = _insert_above_anchor(text, _COMPOSE_ENV_ANCHOR, env_lines)
    text = _insert_above_anchor(text, _COMPOSE_VOLUME_ANCHOR, mount_lines)
    return text


def _print_probe(p: Probe) -> None:
    print(f"\n=== Probe results ===")
    print(f"  project_name:      {p.project_name}")
    cuda_note = {
        "torch-pin":   "  (from torch+cuXXX in dep files)",
        "host-driver": "  (from host nvidia-smi driver capability — no torch dep pinned)",
        "override":    "  (set by --cuda or the is_isaacgym quirk)",
        "default":     "  (static default; no torch+cuXXX, no host nvidia-smi)",
    }.get(p.cuda_source, "")
    print(f"  python_version:    {p.python_version}")
    print(f"  cuda_version:      {p.cuda_version}{cuda_note}")
    print(f"  cudnn_version:     {p.cudnn_version}")
    print(f"  cuda_variant:      {p.cuda_variant}")
    base = _compute_base_image(p)
    src_note = {
        "hub-api":      "  (auto-resolved via Docker Hub API)",
        "static-table": "  (offline fallback to KNOWN_CUDA_TAGS)",
        "synthesized":  "  (last-ditch synthesis; may not exist on Docker Hub)",
    }.get(p.cuda_tag_source, "")
    print(f"  base_image:        {base}{src_note}")
    print(f"  has_uv_lock:       {p.has_uv_lock}")
    print(f"  has_pyproject:     {p.has_pyproject}")
    print(f"  has_setup_py:      {p.has_setup_py}")
    print(f"  has_requirements:  {p.has_requirements}")
    print(f"  quirks:            {p.quirks or []}")
    for quirk, sources in (p.quirk_sources or {}).items():
        print(f"    {quirk}: {', '.join(sources)}")
    print(f"  readme_path:       {p.readme_path or '(none)'}")
    print(f"  markdown_files:    {len(p.markdown_files or [])} indexed")
    if p.existing_dockerfiles:
        print(f"  existing_dockerfiles: {p.existing_dockerfiles}  (agent reads these as install evidence)")
    else:
        print(f"  existing_dockerfiles: (none — pure README-driven flow)")


# ============================================================================
# Subcommands
# ============================================================================

def _validate_repo_signals(repo: Path) -> None:
    """Refuse conda/poetry/pipenv alone; warn when one is there beside uv/pip files."""
    has_uv_signals = any(
        (repo / f).is_file() for f in
        ("uv.lock", "pyproject.toml", "requirements.txt", "setup.py")
    )
    forbidden = check_forbidden(repo)

    if forbidden and not has_uv_signals:
        sys.exit(
            f"error: {repo} contains no pyproject.toml/uv.lock/requirements.txt/setup.py.\n"
            f"       Detected {', '.join(forbidden)} — this skill only supports uv. Migrate first."
        )

    if forbidden:
        print(
            f"warning: detected {', '.join(forbidden)} alongside uv/pip files.\n"
            f"         Rendering uv-based docker/; a lockfile's versions are still the repo's pins.",
            file=sys.stderr,
        )


def _apply_cli_overrides(p: Probe, args) -> None:
    if getattr(args, "project_name", None):
        p.project_name = args.project_name
    if getattr(args, "python", None):
        p.python_version = args.python
    if getattr(args, "cuda", None):
        p.cuda_version = args.cuda
        p.cuda_source = "override"
        try:
            p.cudnn_version = "cudnn9" if int(args.cuda.split(".")[0]) >= 12 else "cudnn8"
        except (ValueError, IndexError):
            pass
    if getattr(args, "cuda_variant", None):
        p.cuda_variant = args.cuda_variant
        for quirk in ("needs_devel_base", "needs_torch_cuda_arch"):
            if args.cuda_variant == "devel" and quirk not in p.quirks:
                p.quirks.append(quirk)
                p.quirk_sources[quirk] = ["--cuda-variant devel"]


_PRESERVE_MARKER = re.compile(r"\s*(?:#|//)\s*nautilus-preserve-(begin|end)\b")


def _preserve_user_blocks(rendered: str, existing_path: Path) -> str:
    """Carry user-edited blocks across a `--force` re-render.

    A block runs from a `# nautilus-preserve-begin` comment line to the next
    `# nautilus-preserve-end` one (`//` comments work too). It goes back above the
    line below it, or else below the nearest line above it, that the new render
    still has.
    """
    if not existing_path.is_file():
        return rendered

    kept: list[str] = []  # existing lines outside any block
    blocks: list[tuple[int, list[str]]] = []  # (kept lines above it, its lines)
    block: list[str] | None = None
    for line in existing_path.read_text().split("\n"):
        m = _PRESERVE_MARKER.match(line)
        if block is None and m and m[1] == "begin":
            block = []
        if block is None:
            kept.append(line)
            continue
        block.append(line)
        if m and m[1] == "end":
            blocks.append((len(kept), block))
            block = None

    out = rendered.split("\n")
    matches = difflib.SequenceMatcher(None, kept, out, autojunk=False).get_matching_blocks()
    for above, block in reversed(blocks):
        at = 0
        for a, b, size in matches:
            if size and a <= above:
                at = b + min(size, above - a)
        out[at:at] = block
    return "\n".join(out)


def _render_to_disk(repo: Path, p: Probe, plan: dict | None, force: bool) -> None:
    """Render every template into <repo>/docker/, replacing only files of an earlier render."""
    out_dir = repo / "docker"
    quirks = set(p.quirks or [])
    templates = TEMPLATE_FILES + ([ISAACGYM_SETUP] if "is_isaacgym" in quirks else [])
    marks = {name: mark for _, name, mark in templates}
    verbatim = {name: (TEMPLATES_DIR / "vulkan" / name).read_text()
                for name in VULKAN_FILES if "needs_vulkan_icd" in quirks}

    def is_ours(name: str, path: Path) -> bool:
        if path.is_symlink() or not path.is_file():  # we write neither links nor directories
            return False
        text = path.read_text(errors="replace")
        return marks[name] in text if name in marks else text == verbatim[name]

    names: dict[str, str] = {}
    for name in [*marks, *verbatim]:
        for target in (name, f"nautilus.{name}")[:1 + (name in RENAMEABLE)]:
            if not os.path.lexists(out_dir / target) or is_ours(name, out_dir / target):
                names[name] = target
                break
        else:
            sys.exit(f"\nerror: the repo has its own docker/{name}, a name the renderer needs, "
                     "and the renderer replaces only files it wrote.\n       Nothing was written.")
    if not force and any((out_dir / names[name]).exists() for name in marks):
        sys.exit(f"\nerror: {out_dir} holds an earlier render. Pass --force to overwrite it.")
    out_dir.mkdir(parents=True, exist_ok=True)

    all_unresolved: set[str] = set()
    print()
    _write_docker_env(out_dir, _slug(p.project_name))
    for tpl_name, out_name, _ in templates:
        rendered = render_file((TEMPLATES_DIR / tpl_name).read_text(), p, plan=plan)

        if out_name.startswith("docker-compose."):
            rendered = _apply_runtime_mounts_and_env(rendered, p, plan)
        for name, target in names.items():
            rendered = rendered.replace(f"docker/{name}", f"docker/{target}")

        all_unresolved.update(find_unresolved(rendered))

        out_path = out_dir / names[out_name]
        rendered = _preserve_user_blocks(rendered, out_path)
        out_path.write_text(rendered)
        if out_name in EXECUTABLE_FILES:
            mode_bits = out_path.stat().st_mode
            out_path.chmod(mode_bits | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        print(f"  wrote {out_path}")

    for name, text in verbatim.items():
        out_path = out_dir / names[name]
        out_path.write_text(text)
        print(f"  wrote {out_path}")

    if all_unresolved:
        print(f"\nwarning: unresolved placeholders (fill in manually):", file=sys.stderr)
        for ph in sorted(all_unresolved):
            print(f"  {ph}", file=sys.stderr)


_DOCKER_ENV_MARKER = "# nautilus-managed defaults"
_DOCKER_ENV_TEMPLATE = (
    "{marker} for docker compose.\n"
    "# To build under another tag, edit IMAGE only; leave the marker line.\n"
    "IMAGE={image}\n"
)


def _write_docker_env(out_dir: Path, slug: str) -> None:
    """Write a default ``docker/.env`` so docker compose picks up ``IMAGE=`` automatically.

    If the file, or a link, exists without ``_DOCKER_ENV_MARKER`` on its first line,
    leave it alone — the user has their own .env we must not clobber. With the marker,
    rewrite it, keeping an IMAGE that was edited: one that is not the default in
    the compose file of the previous render. Call this before overwriting that file.
    """
    env_path = out_dir / ".env"
    image = f"{slug}:local"
    if os.path.lexists(env_path):
        try:
            text = env_path.read_text()
        except OSError:
            text = ""
        if _DOCKER_ENV_MARKER not in text.partition("\n")[0]:
            print(f"  kept user-owned {env_path} (no nautilus marker)")
            return
        compose = out_dir / "docker-compose.headless.yaml"
        previous = compose.read_text() if compose.is_file() else ""
        current = re.search(r"^IMAGE=(\S+)", text, re.MULTILINE)
        if current and f"${{IMAGE:-{current[1]}}}" not in previous:
            image = current[1]
    env_path.write_text(_DOCKER_ENV_TEMPLATE.format(marker=_DOCKER_ENV_MARKER, image=image))
    print(f"  wrote {env_path}")


def do_probe(args) -> None:
    repo = args.repo.resolve()
    if not repo.is_dir():
        sys.exit(f"error: repo root {repo} is not a directory")
    _validate_repo_signals(repo)

    p = probe_repo(repo)
    _apply_cli_overrides(p, args)
    _print_probe(p)

    probe_path = write_probe_json(p, repo)
    print(f"\nwrote {probe_path} ({len(p.markdown_files or [])} markdown files indexed)")
    print("next step: read the repo's docs, write .nautilus/install_plan.json, then `render`.")


def do_render(args) -> None:
    repo = args.repo.resolve()
    if not repo.is_dir():
        sys.exit(f"error: repo root {repo} is not a directory")

    probe_dict = read_probe_json(repo)
    if probe_dict is None:
        sys.exit(
            f"error: {repo}/.nautilus/probe.json missing.\n"
            f"       Run `python render_base.py probe {repo}` first."
        )
    p = _probe_from_dict(probe_dict)
    _apply_cli_overrides(p, args)

    plan = read_install_plan_json(repo)
    if (not (p.has_pyproject or p.has_uv_lock or p.has_requirements or p.has_setup_py)
            and not (plan or {}).get("installation_steps")):
        sys.exit(
            f"error: {repo} has no dependency file, so install_plan.json must hold its\n"
            f"       installation_steps, taken from its docs."
        )
    if (p.has_pyproject and not (p.has_uv_lock or p.pyproject_lists_dependencies
                                 or p.has_requirements)
            and not (plan or {}).get("installation_steps")):
        sys.exit(
            f"error: {repo}/pyproject.toml has no [project] table whose dependencies uv reads\n"
            f"       without its build backend, so install_plan.json must hold\n"
            f"       installation_steps that list them."
        )
    missing = {q: s for q, s in _find_quirks(repo).items() if q not in p.quirks}
    if missing:
        sys.exit(
            f"error: probe.json lacks quirk(s) that the dependency files or the plan trigger:\n"
            f"       {missing}\n"
            f"       Run `probe` again with the same flags, then `render`."
        )
    if plan is None:
        print(
            "note: no install_plan.json — falling back to the probe-only install block.",
            file=sys.stderr,
        )

    _print_probe(p)
    _render_to_disk(repo, p, plan, args.force)
    print(f"\nnext steps:")
    print(f"  cd {repo}")
    print(f"  bash docker/check_prereqs.sh")
    slug = _slug(p.project_name)
    print(f"  docker compose -p {slug} -f docker/docker-compose.headless.yaml build")
    print(f"  docker compose -p {slug} -f docker/docker-compose.headless.yaml up -d")


def main() -> None:
    parser = argparse.ArgumentParser(prog="render_base.py", description=__doc__.split("\n")[0])
    parser.add_argument("cmd", choices=["probe", "render"])
    parser.add_argument("repo", type=Path, help="Repo root")
    parser.add_argument("--force", action="store_true", help="Overwrite an earlier render; never a file the repo ships")
    parser.add_argument("--python", help="Override Python version (e.g. 3.11)")
    parser.add_argument("--cuda", help="Override CUDA version (e.g. 12.1)")
    parser.add_argument("--cuda-variant", choices=["devel", "runtime"], help="Override CUDA base variant")
    parser.add_argument("--project-name", help="Override project name")
    args = parser.parse_args()

    if args.cmd == "probe":
        do_probe(args)
    else:
        do_render(args)


if __name__ == "__main__":
    main()

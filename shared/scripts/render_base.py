#!/usr/bin/env python3
"""Render docker/ scaffolding for a Python + uv project (GPU-only).

Detects Python version, CUDA (from torch+cuXXX), and C++-extension packages,
then builds an nvidia/cuda base image. CPU-only projects are not supported.

Only supports uv-managed Python projects; rejects conda/poetry/pipenv setups
that lack a pyproject.toml / uv.lock / requirements.txt.
"""
from __future__ import annotations

import argparse
import re
import stat
import sys
from dataclasses import dataclass
from pathlib import Path

try:
    import tomllib
except ImportError:  # Python < 3.11
    tomllib = None

DEFAULT_PYTHON = "3.10"
DEFAULT_CUDA = "11.8"
DEFAULT_UBUNTU = "22.04"

SCRIPT_DIR = Path(__file__).resolve().parent
TEMPLATES_DIR = SCRIPT_DIR.parent / "templates"

TEMPLATE_FILES = [
    ("Dockerfile.template", "Dockerfile"),
    ("entrypoint.sh.template", "entrypoint.sh"),
    ("check_prereqs.sh.template", "check_prereqs.sh"),
    ("docker-compose.headless.yaml.template", "docker-compose.headless.yaml"),
    ("docker-compose.x11.yaml.template", "docker-compose.x11.yaml"),
    ("README.md.template", "README.md"),
]

EXECUTABLE_FILES = {"entrypoint.sh", "check_prereqs.sh"}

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
    python_version: str = DEFAULT_PYTHON
    cuda_version: str = DEFAULT_CUDA
    cudnn_version: str = "cudnn8"
    cuda_variant: str = "runtime"
    ubuntu_version: str = DEFAULT_UBUNTU
    has_uv_lock: bool = False
    has_pyproject: bool = False
    has_setup_py: bool = False
    has_requirements: bool = False
    has_flash_attn: bool = False
    needs_render_libs: bool = False
    torch_cuda_detected: bool = False


def _collect_dep_text(repo: Path) -> str:
    parts: list[str] = []
    for name in ("pyproject.toml", "requirements.txt", "uv.lock", "setup.py", "setup.cfg"):
        p = repo / name
        if p.is_file():
            try:
                parts.append(p.read_text(errors="replace"))
            except OSError:
                pass
    return "\n".join(parts)


def _parse_python_version(text: str) -> str | None:
    m = re.search(r"(?:requires-python|python_requires)\s*=\s*['\"]?\s*>=?\s*(\d+\.\d+)", text)
    return m.group(1) if m else None


def _parse_cuda_version(text: str) -> str | None:
    # matches  torch==2.3.0+cu118 , torch>=2.1+cu121 , +cu124 , etc.
    m = re.search(r"\+cu(\d{2,3})", text)
    if not m:
        return None
    raw = m.group(1)
    if len(raw) == 3:
        return f"{raw[0:2]}.{raw[2]}"
    if len(raw) == 2:
        return f"{raw[0]}.{raw[1]}"
    return None


def probe_repo(repo: Path) -> Probe:
    p = Probe()
    p.project_name = repo.resolve().name
    p.has_pyproject = (repo / "pyproject.toml").is_file()
    p.has_uv_lock = (repo / "uv.lock").is_file()
    p.has_setup_py = (repo / "setup.py").is_file()
    p.has_requirements = (repo / "requirements.txt").is_file()

    if p.has_pyproject and tomllib is not None:
        try:
            data = tomllib.loads((repo / "pyproject.toml").read_text())
            name = data.get("project", {}).get("name")
            if name:
                p.project_name = str(name)
        except Exception:
            pass

    dep_text = _collect_dep_text(repo)

    py = _parse_python_version(dep_text)
    if py:
        p.python_version = py

    cuda = _parse_cuda_version(dep_text)
    if cuda:
        p.cuda_version = cuda
        p.torch_cuda_detected = True

    try:
        major = int(p.cuda_version.split(".")[0])
        p.cudnn_version = "cudnn9" if major >= 12 else "cudnn8"
    except (ValueError, IndexError):
        p.cudnn_version = "cudnn8"

    if re.search(r"flash[-_]attn|\bapex\b|mamba[-_]ssm", dep_text, re.IGNORECASE):
        p.cuda_variant = "devel"
    if re.search(r"flash[-_]attn", dep_text, re.IGNORECASE):
        p.has_flash_attn = True

    if re.search(r"mujoco|robosuite|gymnasium|panda3d", dep_text, re.IGNORECASE):
        p.needs_render_libs = True

    return p


def check_forbidden(repo: Path) -> list[str]:
    return [f"{f} ({tool})" for f, tool in FORBIDDEN.items() if (repo / f).is_file()]


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9-]+", "-", name.lower()).strip("-") or "app"


def _compute_base_image(p: Probe) -> str:
    return f"nvidia/cuda:{p.cuda_version}.0-{p.cudnn_version}-{p.cuda_variant}-ubuntu{p.ubuntu_version}"


def render_file(template_text: str, p: Probe) -> str:
    text = template_text

    slug = _slug(p.project_name)
    replacements = {
        "{{PROJECT_NAME}}": p.project_name,
        "{{BASE_IMAGE}}": _compute_base_image(p),
        "{{CUDA_VERSION}}": p.cuda_version,
        "{{CUDNN_VERSION}}": p.cudnn_version,
        "{{CUDA_VARIANT}}": p.cuda_variant,
        "{{UBUNTU_VERSION}}": p.ubuntu_version,
        "{{PYTHON_VERSION}}": p.python_version,
        "{{PROJECT_TITLE}}": p.project_name,
        "{{SERVICE_NAME}}": slug,
        "{{IMAGE_NAME}}": slug,
        "{{CONTAINER_NAME}}": slug,
        "{{EXTRA_APT_PACKAGES}}": "",
        "{{CONDITIONAL_RENDERING_LIBS}}": "",
        "{{THIRD_PARTY_DEPS}}": "",
        "{{EXTRA_PIP_INSTALLS}}": "",
        "{{EXTRA_ENTRYPOINT_STEPS}}": "",
    }
    for k, v in replacements.items():
        text = text.replace(k, v)
    return text


def find_unresolved(text: str) -> list[str]:
    return sorted(set(re.findall(r"\{\{[#/]?[A-Z_][A-Z0-9_]*\}\}", text)))


def _print_probe(p: Probe) -> None:
    print(f"\n=== Probe results ===")
    print(f"  project_name:      {p.project_name}")
    print(f"  python_version:    {p.python_version}")
    cuda_note = "" if p.torch_cuda_detected else "  (default; no torch+cuXXX detected)"
    print(f"  cuda_version:      {p.cuda_version}{cuda_note}")
    print(f"  cudnn_version:     {p.cudnn_version}")
    print(f"  cuda_variant:      {p.cuda_variant}")
    print(f"  base_image:        {_compute_base_image(p)}")
    print(f"  has_uv_lock:       {p.has_uv_lock}")
    print(f"  has_pyproject:     {p.has_pyproject}")
    print(f"  has_setup_py:      {p.has_setup_py}")
    print(f"  has_requirements:  {p.has_requirements}")
    print(f"  has_flash_attn:    {p.has_flash_attn}")
    print(f"  needs_render_libs: {p.needs_render_libs}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Render docker/ scaffolding for a Python + uv project.",
    )
    parser.add_argument("repo", type=Path, help="Repo root (must contain pyproject.toml or requirements.txt)")
    parser.add_argument("--dry-run", action="store_true", help="Print probe, write nothing")
    parser.add_argument("--force", action="store_true", help="Overwrite existing docker/")
    parser.add_argument("--python", help="Override Python version (e.g. 3.11)")
    parser.add_argument("--cuda", help="Override CUDA version (e.g. 12.1)")
    parser.add_argument("--cuda-variant", choices=["devel", "runtime"], help="Override CUDA base variant")
    parser.add_argument("--project-name", help="Override project name")
    args = parser.parse_args()

    repo = args.repo.resolve()
    if not repo.is_dir():
        sys.exit(f"error: repo root {repo} is not a directory")

    has_uv_signals = any((repo / f).is_file() for f in ("uv.lock", "pyproject.toml", "requirements.txt"))
    forbidden = check_forbidden(repo)

    if not has_uv_signals:
        msg = f"error: {repo} contains no pyproject.toml/uv.lock/requirements.txt."
        if forbidden:
            msg += f"\n       Detected {', '.join(forbidden)} — this skill only supports uv. Migrate first."
        sys.exit(msg)

    if forbidden:
        print(
            f"warning: detected {', '.join(forbidden)} alongside uv/pip files.\n"
            f"         Rendering uv-based docker/ anyway; remove those files to avoid confusion.",
            file=sys.stderr,
        )

    p = probe_repo(repo)

    if args.project_name:
        p.project_name = args.project_name
    if args.python:
        p.python_version = args.python
    if args.cuda:
        p.cuda_version = args.cuda
        try:
            p.cudnn_version = "cudnn9" if int(args.cuda.split(".")[0]) >= 12 else "cudnn8"
        except (ValueError, IndexError):
            pass
    if args.cuda_variant:
        p.cuda_variant = args.cuda_variant

    _print_probe(p)

    out_dir = repo / "docker"

    if args.dry_run:
        print(f"\n[dry-run] would write:")
        for _, out_name in TEMPLATE_FILES:
            print(f"  {out_dir / out_name}")
        return

    if out_dir.exists() and not args.force:
        sys.exit(f"\nerror: {out_dir} already exists. Pass --force to overwrite.")

    out_dir.mkdir(parents=True, exist_ok=True)

    all_unresolved: set[str] = set()
    print()
    for tpl_name, out_name in TEMPLATE_FILES:
        tpl_path = TEMPLATES_DIR / tpl_name
        if not tpl_path.is_file():
            sys.exit(f"error: template {tpl_path} missing")
        rendered = render_file(tpl_path.read_text(), p)
        all_unresolved.update(find_unresolved(rendered))

        out_path = out_dir / out_name
        out_path.write_text(rendered)
        if out_name in EXECUTABLE_FILES:
            mode_bits = out_path.stat().st_mode
            out_path.chmod(mode_bits | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        print(f"  wrote {out_path}")

    if all_unresolved:
        print(f"\nwarning: unresolved placeholders (fill in manually):", file=sys.stderr)
        for ph in sorted(all_unresolved):
            print(f"  {ph}", file=sys.stderr)

    print(f"\nnext steps:")
    print(f"  cd {repo}")
    print(f"  bash docker/check_prereqs.sh")
    print(f"  docker compose -f docker/docker-compose.headless.yaml build")
    print(f"  docker compose -f docker/docker-compose.headless.yaml up -d")


if __name__ == "__main__":
    main()

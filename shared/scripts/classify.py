#!/usr/bin/env python3
"""Classify a Python GPU repo and dispatch to the right sub-skill.

Reads the repo's pyproject.toml / setup.py / requirements.txt / imports to
decide whether it's a plain project, simulation benchmark, policy-serving
project, or robot-integration project. Prints the classification as a single
word; also writes it to docker/.classification for downstream sub-skills.

Usage:
    python classify.py <repo_root>

Exit codes:
    0  — classification written
    1  — repo does not exist / not readable
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path


BENCHMARK_MARKERS = {
    "mujoco", "mujoco-py", "mujoco_py", "dm_control",
    "robosuite", "sapien", "mani_skill", "mani-skill",
    "libero", "robocasa", "brax", "mujoco-mjx", "mujoco_mjx",
    "isaacgym", "isaac-gym", "rlbench", "pyrep",
}

POLICY_MARKERS = {
    "openpi", "openpi-client", "openpi_client",
    "lerobot", "diffusion_policy", "diffusers-pytorch",
    "policy_websocket",
}

ROBOT_MARKERS = {
    "rospy", "rclpy", "franka_interface", "frankx",
    "pyrealsense2", "pyrobot", "robotiq",
}


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return ""


def _collect_deps_text(repo: Path) -> str:
    """Concatenate all dependency-declaring files into one string for matching."""
    parts = []
    for name in ("pyproject.toml", "setup.py", "setup.cfg", "requirements.txt"):
        p = repo / name
        if p.is_file():
            parts.append(_read(p))
    # Also grab first-level imports from any top-level Python file
    for py in sorted(repo.glob("*.py"))[:20]:
        parts.append(_read(py))
    return "\n".join(parts).lower()


def _has_marker(text: str, markers: set[str]) -> bool:
    for m in markers:
        # word-boundary-ish match (handles "mujoco==2.3" and "import mujoco")
        if m in text:
            return True
    return False


def classify(repo: Path) -> str:
    text = _collect_deps_text(repo)
    is_benchmark = _has_marker(text, BENCHMARK_MARKERS)
    is_robot = _has_marker(text, ROBOT_MARKERS)
    is_policy = _has_marker(text, POLICY_MARKERS)

    # Robot trumps benchmark (a real-robot repo that happens to simulate is still robot).
    # Policy trumps benchmark (serving infra is policy-shaped; users would name it so).
    if is_robot:
        return "robot"
    if is_policy and not is_benchmark:
        return "policy"
    if is_benchmark:
        return "benchmark"
    return "plain"


def main() -> int:
    parser = argparse.ArgumentParser(description="Classify a repo for env-generator dispatch.")
    parser.add_argument("repo", type=Path, help="Path to repo root")
    parser.add_argument("--write", action="store_true",
                        help="Write classification to <repo>/docker/.classification")
    args = parser.parse_args()

    if not args.repo.is_dir():
        print(f"ERROR: {args.repo} is not a directory", file=sys.stderr)
        return 1

    label = classify(args.repo)
    print(label)

    if args.write:
        docker_dir = args.repo / "docker"
        docker_dir.mkdir(parents=True, exist_ok=True)
        (docker_dir / ".classification").write_text(label + "\n")

    return 0


if __name__ == "__main__":
    sys.exit(main())

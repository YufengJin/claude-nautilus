#!/usr/bin/env python3
"""Extend base docker/ (produced by env-generator) with benchmark-specific bits.

Reads existing docker/Dockerfile + docker/docker-compose.{headless,x11}.yaml
and inserts benchmark-only RUN lines / env vars / volume mounts ABOVE their
respective extension anchor markers:

    # <<<EXTENSION_INSERT_ABOVE>>>                (Dockerfile)
    # <<<EXTENSION_ENV_INSERT_ABOVE>>>            (compose environment:)
    # <<<EXTENSION_VOLUME_INSERT_ABOVE>>>         (compose volumes:)
    # <<<EXTENSION_ENTRYPOINT_INSERT_ABOVE>>>     (entrypoint.sh)

Idempotent: if the anchor already has the insertion block above it, skip it.

Flags passed via CLI (all optional booleans or strings):
    --is-il               install policy_websocket pip package
    --needs-vulkan        install libvulkan1 + copy nvidia_icd.json / layers
    --cuda-ext            set TORCH_CUDA_ARCH_LIST + CUDA_HOME env
    --needs-sb3           install stable-baselines3[extra]
    --third-party-sim-mount PATH   add host->container mount (e.g. CoppeliaSim)
    --third-party-sim-env KEY=VAL  add env var (e.g. COPPELIASIM_ROOT=/coppeliasim)

Usage:
    python extend_base.py <repo_root> --is-il --cuda-ext
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import List


# Where to pull the policy_websocket library from. Default points at YufengJin's
# fork (the canonical at the time of writing); can be overridden via env var so
# downstream forks/releases / private mirrors don't have to patch the source.
POLICY_WEBSOCKET_GIT_URL = os.environ.get(
    "POLICY_WEBSOCKET_GIT_URL",
    "git+https://github.com/YufengJin/policy_websocket.git",
)


DOCKERFILE_ANCHOR = "# <<<EXTENSION_INSERT_ABOVE>>>"
COMPOSE_ENV_ANCHOR = "# <<<EXTENSION_ENV_INSERT_ABOVE>>>"
COMPOSE_VOLUME_ANCHOR = "# <<<EXTENSION_VOLUME_INSERT_ABOVE>>>"
ENTRYPOINT_ANCHOR = "# <<<EXTENSION_ENTRYPOINT_INSERT_ABOVE>>>"

# Sentinel to mark our own insertion block — lets us re-run idempotently.
OPEN = "# --- benchmark-generator extensions (BEGIN) ---"
CLOSE = "# --- benchmark-generator extensions (END) ---"


def _insert_before_anchor(text: str, anchor: str, block: List[str]) -> str:
    """Insert `block` lines above `anchor` in `text`. Idempotent via OPEN/CLOSE sentinels."""
    if anchor not in text:
        raise RuntimeError(f"anchor {anchor!r} not found — base template may be stale")
    if OPEN in text:
        # Remove prior extension block first (idempotent re-run)
        before, _, rest = text.partition(OPEN)
        _, _, after = rest.partition(CLOSE + "\n")
        text = before + after
    if not block:
        return text
    joined = "\n".join([OPEN] + block + [CLOSE, ""])
    idx = text.index(anchor)
    return text[:idx] + joined + text[idx:]


def extend_dockerfile(repo: Path, flags) -> None:
    path = repo / "docker" / "Dockerfile"
    if not path.is_file():
        raise FileNotFoundError(
            f"{path} missing — base docker/ not generated; run env-generator first")
    text = path.read_text()
    block: List[str] = []

    if flags.cuda_ext:
        block.append(
            'ENV CUDA_HOME=/usr/local/cuda\n'
            'ENV TORCH_CUDA_ARCH_LIST="7.0;7.5;8.0;8.6;8.9;9.0+PTX"')

    if flags.needs_vulkan:
        # mesa-vulkan-drivers: provides lvp (Lavapipe CPU rasterizer) as the
        # fallback ICD, so the Vulkan loader has at least one working ICD
        # even when the NVIDIA one cannot negotiate (e.g. ABI mismatch
        # between Ubuntu 22.04 vulkan-loader 1.3.204 and host driver 570+).
        #
        # libegl1 / libegl-mesa0 / libosmesa6 (TS-041): WITHOUT these EGL
        # userspace libs, libGLX_nvidia.so.0's
        # vk_icdNegotiateLoaderICDInterfaceVersion(7) returns
        # VK_ERROR_INCOMPATIBLE_DRIVER (-3), so the NVIDIA ICD is silently
        # skipped and SAPIEN's RenderSystem(cuda) only sees lvp -> raises
        # `Failed to find a supported physical device "cuda:0"`. Installing
        # them lets the negotiation succeed and the GPU appears as a Vulkan
        # device. Verified against ManiSkill3 + SAPIEN 3.0.x on cuda:12.8
        # runtime base + driver 570.211.01.
        block.append(
            'RUN apt-get update && apt-get install -y --no-install-recommends \\\n'
            '    libvulkan1 vulkan-tools libvulkan-dev mesa-vulkan-drivers \\\n'
            '    libegl1 libegl-mesa0 libosmesa6 \\\n'
            '    libjpeg-dev libpng-dev xvfb \\\n'
            '    libxrandr2 libxcursor1 libxdamage1 libxi6 libxtst6 \\\n'
            ' && rm -rf /var/lib/apt/lists/*\n'
            'COPY docker/nvidia_icd.json /usr/share/vulkan/icd.d/nvidia_icd.json\n'
            'COPY docker/nvidia_layers.json /etc/vulkan/implicit_layer.d/nvidia_layers.json')

    if flags.needs_sb3:
        # sb3 itself + Hydra (train_rl_policy_sb3.py uses @hydra.main)
        # + DataLogger backends (utils/data_logger.py imports both).
        # Bundled here because base Dockerfile may predate this skill (e.g.
        # already_verified path) and miss the deps.
        block.append(
            'RUN uv pip install "stable-baselines3[extra]" '
            'hydra-core omegaconf wandb tensorboardX')

    if flags.is_il:
        # `policy_websocket` pulls msgpack as a transitive dep, and msgpack's
        # build matrix sometimes resolves to an older numpy (e.g. 1.26.x) that
        # downgrades the base image's numpy and breaks repos that pin
        # `numpy==2.x` (robocasa hits this; see TS-034). Capture the existing
        # numpy version BEFORE the install, and reassert it AFTER.
        block.append(
            '# Capture base numpy version so we can restore it if msgpack\n'
            '# transitively downgrades it (see TS-034).\n'
            'RUN python -c "import numpy; print(numpy.__version__)" > /tmp/numpy.frozen 2>/dev/null || true\n'
            '# Policy WebSocket (run_demo, run_eval, test_random_policy_server)\n'
            f'RUN uv pip install {POLICY_WEBSOCKET_GIT_URL}\n'
            '# Reassert original numpy — undoes any silent downgrade from\n'
            '# msgpack/policy_websocket transitive resolution.\n'
            'RUN _NP=$(cat /tmp/numpy.frozen 2>/dev/null) && \\\n'
            '    if [ -n "$_NP" ]; then \\\n'
            '        uv pip install --force-reinstall "numpy==$_NP" --index-strategy unsafe-best-match; \\\n'
            '    fi && rm -f /tmp/numpy.frozen')

    new = _insert_before_anchor(text, DOCKERFILE_ANCHOR, block)
    if new != text:
        path.write_text(new)
        print(f"✓ extended {path}")


def extend_compose(repo: Path, flags) -> None:
    for fname in ("docker-compose.headless.yaml", "docker-compose.x11.yaml"):
        path = repo / "docker" / fname
        if not path.is_file():
            continue
        text = path.read_text()
        env_block: List[str] = []
        vol_block: List[str] = []

        for kv in flags.third_party_sim_env or []:
            env_block.append(f"      - {kv}")

        for mount in flags.third_party_sim_mount or []:
            vol_block.append(f"      - {mount}")

        new = text
        if env_block:
            new = _insert_before_anchor(new, COMPOSE_ENV_ANCHOR, env_block)
        if vol_block:
            new = _insert_before_anchor(new, COMPOSE_VOLUME_ANCHOR, vol_block)
        if new != text:
            path.write_text(new)
            print(f"✓ extended {path}")


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("repo", type=Path)
    p.add_argument("--is-il", action="store_true")
    p.add_argument("--needs-vulkan", action="store_true")
    p.add_argument("--cuda-ext", action="store_true")
    p.add_argument("--needs-sb3", action="store_true")
    p.add_argument("--third-party-sim-mount", action="append", default=[],
                   help="compose-style volume mapping, e.g. '~/CoppeliaSim:/coppeliasim'")
    p.add_argument("--third-party-sim-env", action="append", default=[],
                   help="env var KEY=VAL, e.g. 'COPPELIASIM_ROOT=/coppeliasim'")
    args = p.parse_args()

    if not args.repo.is_dir():
        print(f"ERROR: {args.repo} not a directory", file=sys.stderr)
        return 1

    extend_dockerfile(args.repo, args)
    extend_compose(args.repo, args)
    return 0


if __name__ == "__main__":
    sys.exit(main())

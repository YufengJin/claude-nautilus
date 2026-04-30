#!/usr/bin/env bash
# nautilus host-side prerequisites: uv + Docker + NVIDIA Container Toolkit.
#
# Detects what is already installed and only does what is missing.
# Requires sudo / root for Docker + NVIDIA Container Toolkit installation.
# uv is installed for the invoking (non-root) user.
#
# Usage:
#     sudo ./scripts/install/install_prerequisites.sh
#     sudo ./scripts/install/install_prerequisites.sh --skip-uv --skip-toolkit
#
# Supported distros: Ubuntu 20.04 / 22.04 / 24.04, Debian 11 / 12.
set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
SKIP_UV=0
SKIP_DOCKER=0
SKIP_TOOLKIT=0

usage() {
    cat <<EOF
Usage: sudo $(basename "$0") [--skip-uv] [--skip-docker] [--skip-toolkit] [-h|--help]

Installs the three host-side tools nautilus needs:
    1. uv      (no sudo, MCP server bootstrap)
    2. Docker  (sudo, container runtime + Compose v2)
    3. NVIDIA Container Toolkit (sudo, GPU passthrough)

Each step is idempotent — re-running is safe.
After install, log out and back in so the docker group + uv PATH take effect.
EOF
}

for arg in "$@"; do
    case "$arg" in
        --skip-uv)      SKIP_UV=1 ;;
        --skip-docker)  SKIP_DOCKER=1 ;;
        --skip-toolkit) SKIP_TOOLKIT=1 ;;
        -h|--help)      usage; exit 0 ;;
        *)              echo "Unknown flag: $arg"; usage; exit 1 ;;
    esac
done

echo "=========================================="
echo "  nautilus prerequisites install"
echo "=========================================="
echo ""

# 1. uv (no sudo path; if running under sudo, install for SUDO_USER)
if [ "$SKIP_UV" = 1 ]; then
    echo "(skipping uv per --skip-uv)"
else
    echo "--- 1/3: uv ---"
    if [ "$EUID" -eq 0 ] && [ -n "${SUDO_USER:-}" ]; then
        sudo -u "$SUDO_USER" bash "$SCRIPT_DIR/install_uv.sh"
    else
        bash "$SCRIPT_DIR/install_uv.sh"
    fi
fi
echo ""

# Steps 2 + 3 require root
if [ "$SKIP_DOCKER" = 1 ] && [ "$SKIP_TOOLKIT" = 1 ]; then
    echo "(skipping docker + toolkit; uv-only run done)"
    exit 0
fi

if [ "$EUID" -ne 0 ]; then
    echo "ERROR: docker + nvidia toolkit steps need sudo. Re-run as: sudo $0"
    exit 1
fi

if [ "$SKIP_DOCKER" = 1 ]; then
    echo "(skipping docker per --skip-docker)"
else
    echo "--- 2/3: docker ---"
    bash "$SCRIPT_DIR/install_docker.sh"
fi
echo ""

if [ "$SKIP_TOOLKIT" = 1 ]; then
    echo "(skipping nvidia-container-toolkit per --skip-toolkit)"
else
    echo "--- 3/3: nvidia-container-toolkit ---"
    bash "$SCRIPT_DIR/install_nvidia_toolkit.sh"
fi
echo ""

echo "=========================================="
echo "  All steps complete"
echo "=========================================="
echo ""
echo "Next:"
echo "  1. Log out and back in so the 'docker' group + uv PATH take effect."
echo "  2. In Claude Code:"
echo "        /plugin marketplace add YufengJin/claude-nautilus"
echo "        /plugin install nautilus@nautilus"
echo "  3. /help  (should show /benchmark and /policy)"

#!/usr/bin/env bash
# Install NVIDIA Container Toolkit so Docker can pass the host GPU into containers.
# Idempotent: skips if already installed. Requires sudo / root + an existing
# NVIDIA driver (`nvidia-smi` must work on the host).
set -e

if [ "$EUID" -ne 0 ]; then
    echo "ERROR: run as root (use sudo)"
    exit 1
fi

# Already installed?
if dpkg -s nvidia-container-toolkit >/dev/null 2>&1; then
    VER=$(dpkg -s nvidia-container-toolkit | grep '^Version:' | awk '{print $2}')
    echo "[nvidia-toolkit] already installed: $VER"
    exit 0
fi

# Driver present?
if ! command -v nvidia-smi >/dev/null 2>&1; then
    echo "ERROR: nvidia-smi not found. Install the NVIDIA driver first:"
    echo "    sudo ubuntu-drivers autoinstall   # or pick a specific version"
    exit 1
fi

# Distro / arch
if [ ! -f /etc/os-release ]; then
    echo "ERROR: /etc/os-release missing"
    exit 1
fi
. /etc/os-release
ARCH=$(dpkg --print-architecture)

echo "[nvidia-toolkit] installing on $ID $VERSION_ID ($ARCH) ..."

# Step 1: repo + GPG key (clean any old conflicting list files)
rm -f /etc/apt/sources.list.d/nvidia-container-toolkit.list 2>/dev/null || true
rm -f /etc/apt/sources.list.d/nvidia-*.list 2>/dev/null || true

curl -fsSL https://nvidia.github.io/libnvidia-container/gpgkey | \
    gpg --dearmor --batch --yes -o /usr/share/keyrings/nvidia-container-toolkit-keyring.gpg

cat > /etc/apt/sources.list.d/nvidia-container-toolkit.list <<EOF
deb [signed-by=/usr/share/keyrings/nvidia-container-toolkit-keyring.gpg] https://nvidia.github.io/libnvidia-container/stable/deb/$ARCH /
EOF
echo "[nvidia-toolkit] repo added"

# Step 2: install
apt-get update
apt-get install -y nvidia-container-toolkit
echo "[nvidia-toolkit] package installed"

# Step 3: configure docker runtime + restart
nvidia-ctk runtime configure --runtime=docker
systemctl restart docker
echo "[nvidia-toolkit] docker runtime configured + restarted"

# Step 4: verify (best effort — won't fail script if image pull is blocked)
echo "[nvidia-toolkit] verifying GPU passthrough ..."
if docker run --rm --runtime=nvidia --gpus all nvidia/cuda:11.8.0-base-ubuntu22.04 nvidia-smi >/dev/null 2>&1; then
    echo "[nvidia-toolkit] GPU verified inside container"
else
    echo "[nvidia-toolkit] WARN: verification failed (network / image-pull issue?)"
    echo "    Test manually later:"
    echo "    docker run --rm --gpus all nvidia/cuda:11.8.0-base-ubuntu22.04 nvidia-smi"
fi

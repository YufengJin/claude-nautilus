#!/usr/bin/env bash
# Install Docker CE + Compose v2 plugin (Ubuntu/Debian only).
# Idempotent: skips if docker is already installed. Requires sudo / root.
set -e

if [ "$EUID" -ne 0 ]; then
    echo "ERROR: run as root (use sudo)"
    exit 1
fi

if command -v docker >/dev/null 2>&1; then
    echo "[docker] already installed: $(docker --version)"
    if docker compose version >/dev/null 2>&1; then
        echo "[docker] compose v2 plugin present: $(docker compose version)"
    else
        # NOT a warning-and-success. This script is a PREREQUISITE check, and
        # the next step in env-generator runs `docker compose build`. A host
        # with distro Docker Engine and no `docker-compose-plugin` was told
        # its prerequisites were ready, and failed one step later on a
        # command this script had already noticed was missing.
        echo "[docker] ERROR: docker is installed but the compose v2 plugin is not."
        echo "[docker]        The next step runs 'docker compose build'."
        echo "[docker]        Install it:  apt install docker-compose-plugin"
        exit 1
    fi
    exit 0
fi

# Detect distro
if [ ! -f /etc/os-release ]; then
    echo "ERROR: /etc/os-release missing — cannot detect distro"
    exit 1
fi
. /etc/os-release
case "$ID" in
    ubuntu|debian) ;;
    *)
        echo "ERROR: unsupported distro '$ID'. See https://docs.docker.com/engine/install/"
        exit 1
        ;;
esac

echo "[docker] installing on $ID $VERSION_ID ..."

# Bootstrap deps
apt-get update
apt-get install -y ca-certificates curl gnupg lsb-release

# Add Docker official GPG key
install -m 0755 -d /etc/apt/keyrings
curl -fsSL "https://download.docker.com/linux/$ID/gpg" | \
    gpg --dearmor --batch --yes -o /etc/apt/keyrings/docker.gpg
chmod a+r /etc/apt/keyrings/docker.gpg

# Add Docker apt repository
ARCH=$(dpkg --print-architecture)
CODENAME=$(. /etc/os-release && echo "$VERSION_CODENAME")
cat > /etc/apt/sources.list.d/docker.list <<EOF
deb [arch=$ARCH signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/$ID $CODENAME stable
EOF

# Install
apt-get update
apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin

# Add invoking user to docker group so `docker` works without sudo
INVOKER="${SUDO_USER:-$USER}"
if [ "$INVOKER" != "root" ] && [ -n "$INVOKER" ]; then
    usermod -aG docker "$INVOKER"
    echo "[docker] added '$INVOKER' to docker group — log out and back in for it to take effect"
fi

# Enable + start
systemctl enable --now docker

echo "[docker] installed: $(docker --version)"
echo "[docker] compose: $(docker compose version)"

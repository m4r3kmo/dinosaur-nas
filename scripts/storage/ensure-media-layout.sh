#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
FSTAB_CONFIG="${ROOT_DIR}/storage/fstab.conf"

if [[ "$EUID" -ne 0 ]]; then
    echo "ERROR: Run as root."
    exit 1
fi

TARGET_UID="${SUDO_UID:-1000}"
TARGET_GID="${SUDO_GID:-1000}"

if [[ -f "$FSTAB_CONFIG" ]]; then
    mapfile -t DISK_MOUNTS < <(
        awk '!/^[[:space:]]*#/ && NF >= 6 && $2 ~ /^\/mnt\/disk[0-9]+$/ { print $2 }' "$FSTAB_CONFIG"
    )
else
    DISK_MOUNTS=(/mnt/disk1 /mnt/disk2)
fi

for mp in "${DISK_MOUNTS[@]}"; do
    if ! mountpoint -q "$mp"; then
        echo "ERROR: $mp is not mounted."
        exit 1
    fi
    install -d -m 2775 -o "$TARGET_UID" -g "$TARGET_GID" \
        "${mp}/media" \
        "${mp}/media/movies" \
        "${mp}/media/series" \
        "${mp}/media/music" \
        "${mp}/media/downloads"
    echo "OK: media layout ensured on $mp"
done

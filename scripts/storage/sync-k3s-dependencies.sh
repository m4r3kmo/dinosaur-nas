#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
FSTAB_CONFIG="${ROOT_DIR}/storage/fstab.conf"
DROPIN_DIR="/etc/systemd/system/k3s.service.d"
DROPIN_FILE="${DROPIN_DIR}/storage.conf"

if [[ "$EUID" -ne 0 ]]; then
    echo "ERROR: Run as root."
    exit 1
fi

if [[ ! -f "$FSTAB_CONFIG" ]]; then
    echo "ERROR: Storage configuration not found: $FSTAB_CONFIG"
    exit 1
fi

mapfile -t DISK_MOUNTS < <(
    awk '!/^[[:space:]]*#/ && NF >= 6 && $2 ~ /^\/mnt\/disk[0-9]+$/ { print $2 }' "$FSTAB_CONFIG"
)

if [[ "${#DISK_MOUNTS[@]}" -eq 0 ]]; then
    echo "ERROR: No /mnt/disk* entries found in $FSTAB_CONFIG."
    exit 1
fi

ALL_MOUNTS=("${DISK_MOUNTS[@]}" "/mnt/storage")
UNITS=()
for mp in "${ALL_MOUNTS[@]}"; do
    UNITS+=("$(systemd-escape -p --suffix=mount "$mp")")
done

TMP_FILE="$(mktemp)"
trap 'rm -f "$TMP_FILE"' EXIT

{
    printf '[Unit]\n'
    printf 'Requires=%s\n' "${UNITS[*]}"
    printf 'After=%s\n' "${UNITS[*]}"
    printf '\n[Service]\n'
    for mp in "${ALL_MOUNTS[@]}"; do
        printf 'ExecStartPre=/usr/bin/mountpoint -q %s\n' "$mp"
    done
} > "$TMP_FILE"

mkdir -p "$DROPIN_DIR"
install -m 0644 "$TMP_FILE" "$DROPIN_FILE"
systemctl daemon-reload

echo "Updated $DROPIN_FILE for: ${ALL_MOUNTS[*]}"

#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
FSTAB_CONFIG="${ROOT_DIR}/storage/fstab.conf"
STORAGE_MOUNT="/mnt/storage"

if [[ -f "$FSTAB_CONFIG" ]]; then
    mapfile -t DISK_MOUNTS < <(
        awk '!/^[[:space:]]*#/ && NF >= 6 && $2 ~ /^\/mnt\/disk[0-9]+$/ { print $2 }' "$FSTAB_CONFIG"
    )
else
    DISK_MOUNTS=(/mnt/disk1 /mnt/disk2)
fi

if [[ "${#DISK_MOUNTS[@]}" -eq 0 ]]; then
    echo "ERROR: No /mnt/disk* entries configured."
    exit 1
fi

for path in "${DISK_MOUNTS[@]}" "$STORAGE_MOUNT"; do
    if mountpoint -q "$path"; then
        echo "OK: $path"
    else
        echo "ERROR: $path is not mounted."
        exit 1
    fi
done

if [[ "$(findmnt -n -o FSTYPE --mountpoint "$STORAGE_MOUNT")" != "fuse.mergerfs" ]]; then
    echo "ERROR: Storage is not a mergerfs pool."
    exit 1
fi

if [[ -e "${STORAGE_MOUNT}/.mergerfs" ]]; then
    LIVE_BRANCHES="$(python3 -c 'import os,sys; print(os.getxattr(sys.argv[1], "user.mergerfs.branches").decode())' "${STORAGE_MOUNT}/.mergerfs" 2>/dev/null || true)"
    if [[ -n "$LIVE_BRANCHES" ]]; then
        for mp in "${DISK_MOUNTS[@]}"; do
            if ! grep -qE "(^|:)${mp}(=|:|$)" <<< "$LIVE_BRANCHES"; then
                echo "ERROR: $mp is mounted but missing from live mergerfs branches ($LIVE_BRANCHES)."
                exit 1
            fi
        done
        echo "OK: mergerfs branches = $LIVE_BRANCHES"
    fi
fi

df -hT "${DISK_MOUNTS[@]}" "$STORAGE_MOUNT"

echo "Storage verification successful."

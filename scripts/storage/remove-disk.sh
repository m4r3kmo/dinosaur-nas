#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"

usage() {
    cat <<'EOF'
Usage: remove-disk.sh <slot-number> [--force-nonempty] [--confirm REMOVE-DISK<N>]

Safely removes /mnt/disk<N> from the Dinosaur NAS mergerfs pool with zero
downtime:
  1. Refuses removing disk1 (holds monitoring PVs) or the last remaining disk.
  2. Checks for remaining media files on /mnt/disk<N> (unless --force-nonempty).
  3. Removes /mnt/disk<N> from storage/disks.conf, storage/fstab.conf,
     /etc/fstab, live /mnt/storage mergerfs branches, and K3s systemd deps.
  4. Unmounts /mnt/disk<N> cleanly so the drive can be removed or replaced.

Examples:
  make storage-disks
  make storage-remove-disk SLOT=3
  sudo bash scripts/storage/remove-disk.sh 3 --force-nonempty
EOF
}

if [[ "${EUID}" -ne 0 ]]; then
    echo "ERROR: Run this script as root." >&2
    exit 1
fi

if [[ $# -lt 1 ]]; then
    bash "${ROOT_DIR}/scripts/storage/list-disks.sh"
    echo ""
    usage >&2
    exit 1
fi

SLOT=""
FORCE_NONEMPTY=0
CONFIRM_TOKEN=""

while [[ $# -gt 0 ]]; do
    case "$1" in
        -h|--help)
            usage
            exit 0
            ;;
        --force-nonempty)
            FORCE_NONEMPTY=1
            shift
            ;;
        --confirm)
            CONFIRM_TOKEN="${2:?Missing value for --confirm}"
            shift 2
            ;;
        -*)
            echo "ERROR: Unknown option: $1" >&2
            usage >&2
            exit 1
            ;;
        *)
            if [[ -n "$SLOT" ]]; then
                echo "ERROR: Unexpected extra argument: $1" >&2
                exit 1
            fi
            SLOT="$1"
            shift
            ;;
    esac
done

SLOT="${SLOT#/mnt/disk}"
if ! [[ "$SLOT" =~ ^[1-9][0-9]*$ ]]; then
    echo "ERROR: Invalid slot number: ${SLOT:-<empty>} (expected e.g. 3)." >&2
    exit 1
fi

if [[ "$SLOT" -eq 1 ]]; then
    echo "ERROR: Refusing to remove /mnt/disk1 — it hosts Prometheus/Grafana/Alertmanager local PVs." >&2
    exit 1
fi

DISKS_CONF="${ROOT_DIR}/storage/disks.conf"
FSTAB_CONF="${ROOT_DIR}/storage/fstab.conf"
MOUNT_POINT="/mnt/disk${SLOT}"

if [[ ! -f "$FSTAB_CONF" ]]; then
    echo "ERROR: Missing $FSTAB_CONF." >&2
    exit 1
fi

mapfile -t CURRENT_MOUNTS < <(
    awk '!/^[[:space:]]*#/ && NF >= 6 && $2 ~ /^\/mnt\/disk[0-9]+$/ { print $2 }' "$FSTAB_CONF"
)

FOUND=0
for mp in "${CURRENT_MOUNTS[@]}"; do
    if [[ "$mp" == "$MOUNT_POINT" ]]; then
        FOUND=1
        break
    fi
done

if [[ "$FOUND" -eq 0 ]]; then
    echo "ERROR: $MOUNT_POINT is not configured in $FSTAB_CONF." >&2
    exit 1
fi

if [[ "${#CURRENT_MOUNTS[@]}" -le 1 ]]; then
    echo "ERROR: Refusing to remove the last remaining pool disk ($MOUNT_POINT)." >&2
    exit 1
fi

if mountpoint -q "$MOUNT_POINT"; then
    FILE_COUNT="$(find "$MOUNT_POINT" -mindepth 1 -not -path "${MOUNT_POINT}/lost+found" -not -path "${MOUNT_POINT}/lost+found/*" -type f 2>/dev/null | wc -l | xargs)"
    if [[ "$FILE_COUNT" -gt 0 && "$FORCE_NONEMPTY" -eq 0 ]]; then
        echo "ERROR: $MOUNT_POINT still contains $FILE_COUNT file(s):" >&2
        du -sh "${MOUNT_POINT}"/* 2>/dev/null | grep -v "lost+found" >&2 || true
        echo "" >&2
        echo "Move/evacuate data first, or re-run with --force-nonempty if retiring a failed disk." >&2
        exit 1
    fi
fi

EXPECTED="REMOVE-DISK${SLOT}"
echo "=== Dinosaur NAS Remove Disk ==="
echo "Target mount: $MOUNT_POINT"
echo "Remaining pool mounts after removal:"
for mp in "${CURRENT_MOUNTS[@]}"; do
    [[ "$mp" != "$MOUNT_POINT" ]] && echo "  - $mp"
done
echo ""

if [[ -n "$CONFIRM_TOKEN" ]]; then
    if [[ "$CONFIRM_TOKEN" != "$EXPECTED" ]]; then
        echo "ERROR: --confirm value does not match $EXPECTED." >&2
        exit 1
    fi
else
    printf "Type %s to remove %s from the NAS pool: " "$EXPECTED" "$MOUNT_POINT"
    read -r REPLY
    if [[ "$REPLY" != "$EXPECTED" ]]; then
        echo "ABORTED: Confirmation did not match."
        exit 1
    fi
fi

OWNER_UID="${SUDO_UID:-1000}"
OWNER_GID="${SUDO_GID:-1000}"
BACKUP_DIR="/var/backups/dinosaur-nas"
BACKUP_TS="$(date +%Y%m%d-%H%M%S)"
mkdir -p "$BACKUP_DIR"

# Update storage/disks.conf if present.
if [[ -f "$DISKS_CONF" ]]; then
    cp -a "$DISKS_CONF" "${BACKUP_DIR}/disks.conf.${BACKUP_TS}"
    python3 - "$DISKS_CONF" "$SLOT" <<'PY'
import re
import sys
from pathlib import Path

path = Path(sys.argv[1])
slot = sys.argv[2]
pattern = re.compile(rf"^DISK{re.escape(slot)}(?:_[A-Z]+)?=")
lines = [ln for ln in path.read_text().splitlines() if not pattern.match(ln)]
text = "\n".join(lines).strip() + "\n"
path.write_text(text)
PY
    chown "${OWNER_UID}:${OWNER_GID}" "$DISKS_CONF"
fi

# Update storage/fstab.conf (remove disk entry and rebuild mergerfs line).
cp -a "$FSTAB_CONF" "${BACKUP_DIR}/fstab.conf.${BACKUP_TS}"
python3 - "$FSTAB_CONF" "$MOUNT_POINT" <<'PY'
import re
import sys
from pathlib import Path

fstab_path = Path(sys.argv[1])
drop_mp = sys.argv[2]

lines = [ln.rstrip("\n") for ln in fstab_path.read_text().splitlines() if ln.strip()]
disk_entries = []
mergerfs_line = None
other_lines = []

for ln in lines:
    if ln.lstrip().startswith("#"):
        other_lines.append(ln)
        continue
    parts = ln.split()
    if len(parts) >= 6 and re.fullmatch(r"/mnt/disk[0-9]+", parts[1]):
        if parts[1] != drop_mp:
            disk_entries.append((int(parts[1].removeprefix("/mnt/disk")), parts[1], ln))
    elif len(parts) >= 6 and parts[2] == "fuse.mergerfs":
        mergerfs_line = ln
    else:
        other_lines.append(ln)

disk_entries.sort(key=lambda item: item[0])
mounts = [mp for _, mp, _ in disk_entries]
branches = ":".join(mounts)
requires = ",".join(f"x-systemd.requires-mounts-for={mp}" for mp in mounts)

policy = "epmfs"
minfreespace = "20G"
if mergerfs_line:
    m_pol = re.search(r"category\.create=([^,\s]+)", mergerfs_line)
    if m_pol:
        policy = m_pol.group(1)
    m_free = re.search(r"minfreespace=([^,\s]+)", mergerfs_line)
    if m_free:
        minfreespace = m_free.group(1)

new_mergerfs = (
    f"{branches} /mnt/storage fuse.mergerfs "
    f"defaults,allow_other,cache.files=off,category.create={policy},"
    f"minfreespace={minfreespace},nofail,{requires} 0 0"
)

output = other_lines + [ln for _, _, ln in disk_entries] + [new_mergerfs]
fstab_path.write_text("\n".join(output) + "\n")
PY
chown "${OWNER_UID}:${OWNER_GID}" "$FSTAB_CONF"

echo ""
echo "Updating /etc/fstab and live mergerfs branches (zero-downtime)..."
bash "${ROOT_DIR}/scripts/storage/mount-storage.sh"

echo ""
echo "Updating K3s systemd storage dependencies..."
bash "${ROOT_DIR}/scripts/storage/sync-k3s-dependencies.sh"

echo ""
if mountpoint -q "$MOUNT_POINT"; then
    echo "Unmounting $MOUNT_POINT..."
    UNIT="$(systemd-escape -p --suffix=mount "$MOUNT_POINT")"
    if systemctl stop "$UNIT" 2>/dev/null || umount "$MOUNT_POINT"; then
        echo "OK: $MOUNT_POINT unmounted cleanly."
    else
        echo "WARN: $MOUNT_POINT is still busy (open file descriptors). It has been removed from /etc/fstab, live mergerfs, and K3s deps, and will not mount on next reboot." >&2
    fi
else
    echo "OK: $MOUNT_POINT is already unmounted."
fi

echo ""
echo "=== Disk Removed From Pool ==="
echo "$MOUNT_POINT has been cleanly removed from Dinosaur NAS configuration."

#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"

usage() {
    cat <<'EOF'
Usage: add-disk.sh <device> [--slot N] [--skip-check] [--no-format] [--confirm-erase SERIAL]

Safely validates, tests (via check-disk.sh), formats (ext4), mounts, and
registers a new physical disk into the Dinosaur NAS mergerfs pool with
zero downtime:
  1. Verifies the disk is unmounted and not already part of the NAS/OS.
  2. Runs read-only SMART + short self-test + read speed check (check-disk.sh).
  3. Formats GPT + ext4 after explicit serial-number confirmation.
  4. Updates storage/disks.conf, storage/fstab.conf, /etc/fstab, and K3s deps.
  5. Mounts /mnt/disk<N>, creates media directories, and hot-adds it to
     live /mnt/storage mergerfs pool.

Examples:
  make storage-disks
  make storage-add-disk DEV=/dev/disk/by-id/ata-...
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

DEVICE=""
SLOT=""
SKIP_CHECK=0
NO_FORMAT=0
CONFIRM_ERASE=""

while [[ $# -gt 0 ]]; do
    case "$1" in
        -h|--help)
            usage
            exit 0
            ;;
        --slot)
            SLOT="${2:?Missing value for --slot}"
            shift 2
            ;;
        --skip-check)
            SKIP_CHECK=1
            shift
            ;;
        --no-format)
            NO_FORMAT=1
            shift
            ;;
        --confirm-erase)
            CONFIRM_ERASE="${2:?Missing value for --confirm-erase}"
            shift 2
            ;;
        -*)
            echo "ERROR: Unknown option: $1" >&2
            usage >&2
            exit 1
            ;;
        *)
            if [[ -n "$DEVICE" ]]; then
                echo "ERROR: Unexpected extra argument: $1" >&2
                exit 1
            fi
            DEVICE="$1"
            shift
            ;;
    esac
done

if [[ -z "$DEVICE" || ! -b "$DEVICE" ]]; then
    echo "ERROR: Block device not found: ${DEVICE:-<empty>}" >&2
    exit 1
fi

if [[ "$(lsblk -dn -o TYPE "$DEVICE")" != "disk" ]]; then
    echo "ERROR: Device is not a whole physical disk: $DEVICE" >&2
    exit 1
fi

REAL_DEV="$(readlink -f "$DEVICE")"

# Resolve preferred persistent /dev/disk/by-id path.
BY_ID="$(python3 - "$REAL_DEV" <<'PY'
import os, sys
from pathlib import Path

target = sys.argv[1]
by_id = Path("/dev/disk/by-id")
matches = []
if by_id.is_dir():
    for entry in sorted(by_id.iterdir()):
        if "-part" in entry.name:
            continue
        try:
            if str(entry.resolve()) == target:
                matches.append(str(entry))
        except OSError:
            continue

def rank(p):
    b = os.path.basename(p)
    if b.startswith("ata-"): return (0, len(b), b)
    if b.startswith("nvme-"): return (1, len(b), b)
    if b.startswith("scsi-"): return (2, len(b), b)
    if b.startswith("usb-"): return (3, len(b), b)
    return (4, len(b), b)

matches.sort(key=rank)
print(matches[0] if matches else target)
PY
)"

SERIAL="$(lsblk -dn -o SERIAL "$REAL_DEV" | xargs)"
MODEL="$(lsblk -dn -o MODEL "$REAL_DEV" | xargs)"
SIZE="$(lsblk -dn -o SIZE "$REAL_DEV" | xargs)"

if [[ -z "$SERIAL" ]]; then
    echo "ERROR: Could not read disk serial number for $REAL_DEV." >&2
    exit 1
fi

# Safety check: refuse any disk with active mounts, swap, LVM, or device-mapper.
if lsblk -nr -o MOUNTPOINTS "$REAL_DEV" | grep -q '[^[:space:]]'; then
    echo "ERROR: Disk $REAL_DEV has mounted partitions — refusing to touch it." >&2
    lsblk -o NAME,SIZE,FSTYPE,MOUNTPOINTS "$REAL_DEV" >&2
    exit 1
fi

if lsblk -nr -o TYPE "$REAL_DEV" | grep -qvE '^(disk|part)$'; then
    echo "ERROR: Disk $REAL_DEV has active device mappings (LVM/RAID/crypt) — refusing." >&2
    exit 1
fi

if lsblk -nr -o FSTYPE "$REAL_DEV" | grep -qi '^swap$'; then
    echo "ERROR: Disk $REAL_DEV contains a swap partition — refusing." >&2
    exit 1
fi

DISKS_CONF="${ROOT_DIR}/storage/disks.conf"
FSTAB_CONF="${ROOT_DIR}/storage/fstab.conf"

if [[ ! -f "$DISKS_CONF" || ! -f "$FSTAB_CONF" ]]; then
    echo "ERROR: Expected $DISKS_CONF and $FSTAB_CONF to exist." >&2
    exit 1
fi

if grep -Fq "$SERIAL" "$DISKS_CONF"; then
    echo "ERROR: Serial $SERIAL is already registered in $DISKS_CONF." >&2
    exit 1
fi

while read -r existing_uuid; do
    [[ -z "$existing_uuid" ]] && continue
    if grep -Fq "$existing_uuid" "$FSTAB_CONF" || grep -Fq "$existing_uuid" /etc/fstab; then
        echo "ERROR: Partition UUID $existing_uuid on $REAL_DEV is already in fstab." >&2
        exit 1
    fi
done < <(lsblk -nr -o UUID "$REAL_DEV")

# Determine target /mnt/disk<N> slot.
if [[ -n "$SLOT" ]]; then
    if ! [[ "$SLOT" =~ ^[1-9][0-9]*$ ]]; then
        echo "ERROR: Invalid --slot value: $SLOT (expected positive integer)." >&2
        exit 1
    fi
    if grep -Eq "[[:space:]]/mnt/disk${SLOT}[[:space:]]" "$FSTAB_CONF" /etc/fstab; then
        echo "ERROR: /mnt/disk${SLOT} is already configured in fstab." >&2
        exit 1
    fi
else
    SLOT=1
    while grep -Eq "[[:space:]]/mnt/disk${SLOT}[[:space:]]" "$FSTAB_CONF" /etc/fstab; do
        SLOT=$((SLOT + 1))
    done
fi

MOUNT_POINT="/mnt/disk${SLOT}"
LABEL="dinosaur-data${SLOT}"

echo "=== Dinosaur NAS Add Disk ==="
echo "Target disk:  $BY_ID ($REAL_DEV)"
echo "Model:        $MODEL"
echo "Serial:       $SERIAL"
echo "Size:         $SIZE"
echo "Target mount: $MOUNT_POINT (label: $LABEL)"
echo ""

# Pre-flight health gate (read-only SMART + self-test + read benchmark).
if [[ "$SKIP_CHECK" -eq 0 ]]; then
    echo "Running mandatory pre-flight disk health check..."
    if ! bash "${ROOT_DIR}/scripts/storage/check-disk.sh" "$BY_ID"; then
        echo "" >&2
        echo "ABORTED: Disk failed pre-flight health check. Nothing was modified." >&2
        exit 1
    fi
    echo ""
fi

if [[ "$NO_FORMAT" -eq 1 ]]; then
    PARTITION="$(lsblk -nr -o PATH,TYPE "$REAL_DEV" | awk '$2 == "part" { print $1; exit }')"
    if [[ -z "$PARTITION" || ! -b "$PARTITION" ]]; then
        echo "ERROR: --no-format requested, but no partition found on $REAL_DEV." >&2
        exit 1
    fi
    PART_FS="$(blkid -s TYPE -o value "$PARTITION" || true)"
    if [[ "$PART_FS" != "ext4" ]]; then
        echo "ERROR: --no-format requires an ext4 partition (found: ${PART_FS:-none})." >&2
        exit 1
    fi
    echo "Reusing existing ext4 partition: $PARTITION (no data will be erased)."
else
    echo "WARNING: ALL DATA on $MODEL ($REAL_DEV, S/N: $SERIAL) will be PERMANENTLY ERASED"
    echo "         and formatted as GPT + ext4 ($LABEL -> $MOUNT_POINT)."
    if [[ -n "$CONFIRM_ERASE" ]]; then
        if [[ "$CONFIRM_ERASE" != "$SERIAL" ]]; then
            echo "ERROR: --confirm-erase value does not match disk serial ($SERIAL)." >&2
            exit 1
        fi
    else
        printf "Type the disk serial number (%s) to continue: " "$SERIAL"
        read -r REPLY
        if [[ "$REPLY" != "$SERIAL" ]]; then
            echo "ABORTED: Confirmation did not match serial number."
            exit 1
        fi
    fi

    echo ""
    echo "Partitioning and formatting $REAL_DEV..."
    wipefs -a "$REAL_DEV"
    parted -s "$REAL_DEV" mklabel gpt mkpart primary ext4 1MiB 100%
    partprobe "$REAL_DEV"
    udevadm settle

    PARTITION="$(lsblk -nr -o PATH,TYPE "$REAL_DEV" | awk '$2 == "part" { print $1; exit }')"
    if [[ -z "$PARTITION" || ! -b "$PARTITION" ]]; then
        echo "ERROR: Newly created partition not found on $REAL_DEV." >&2
        exit 1
    fi

    wipefs -a "$PARTITION"
    mkfs.ext4 -m 0 -L "$LABEL" "$PARTITION"
    udevadm settle
fi

UUID="$(blkid -s UUID -o value "$PARTITION")"
if [[ -z "$UUID" ]]; then
    echo "ERROR: Could not read filesystem UUID from $PARTITION." >&2
    exit 1
fi
echo "Partition ready: $PARTITION (UUID=$UUID)"

# Preserve repository file ownership when invoked via sudo.
OWNER_UID="${SUDO_UID:-1000}"
OWNER_GID="${SUDO_GID:-1000}"

# Update storage/disks.conf (with timestamped backup outside git tree).
BACKUP_DIR="/var/backups/dinosaur-nas"
BACKUP_TS="$(date +%Y%m%d-%H%M%S)"
mkdir -p "$BACKUP_DIR"
cp -a "$DISKS_CONF" "${BACKUP_DIR}/disks.conf.${BACKUP_TS}"
{
    printf '\nDISK%s="%s"\n' "$SLOT" "$BY_ID"
    printf 'DISK%s_MOUNT="%s"\n' "$SLOT" "$MOUNT_POINT"
    printf 'DISK%s_LABEL="%s"\n' "$SLOT" "$LABEL"
    printf 'DISK%s_SERIAL="%s"\n' "$SLOT" "$SERIAL"
} >> "$DISKS_CONF"
chown "${OWNER_UID}:${OWNER_GID}" "$DISKS_CONF"

# Update storage/fstab.conf (insert disk entry and rebuild mergerfs line cleanly).
cp -a "$FSTAB_CONF" "${BACKUP_DIR}/fstab.conf.${BACKUP_TS}"
python3 - "$FSTAB_CONF" "$UUID" "$MOUNT_POINT" <<'PY'
import re
import sys
from pathlib import Path

fstab_path = Path(sys.argv[1])
new_uuid = sys.argv[2]
new_mp = sys.argv[3]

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
        disk_entries.append((int(parts[1].removeprefix("/mnt/disk")), parts[1], ln))
    elif len(parts) >= 6 and parts[2] == "fuse.mergerfs":
        mergerfs_line = ln
    else:
        other_lines.append(ln)

disk_entries.append((
    int(new_mp.removeprefix("/mnt/disk")),
    new_mp,
    f"UUID={new_uuid} {new_mp} ext4 defaults,noatime,nofail 0 2",
))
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
echo "Mounting $MOUNT_POINT and hot-adding to live /mnt/storage pool..."
bash "${ROOT_DIR}/scripts/storage/mount-storage.sh"

echo ""
echo "Creating media directories on pool disks..."
bash "${ROOT_DIR}/scripts/storage/ensure-media-layout.sh"

echo ""
echo "Updating K3s systemd storage dependencies..."
bash "${ROOT_DIR}/scripts/storage/sync-k3s-dependencies.sh"

echo ""
echo "=== Disk Successfully Added ==="
echo "Disk $MODEL (S/N: $SERIAL) is mounted at $MOUNT_POINT and active in /mnt/storage."
echo "Note: smartd (DEVICESCAN) and Grafana (mountpoint /mnt/disk[0-9]+) will monitor it automatically."

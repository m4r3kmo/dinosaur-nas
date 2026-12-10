#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"

if [[ "$EUID" -ne 0 ]]; then
    echo "ERROR: Run as root."
    exit 1
fi

FSTAB_CONFIG="${ROOT_DIR}/storage/fstab.conf"
STORAGE_MOUNT="/mnt/storage"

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

CREATE_POLICY="$(
    awk '
        !/^[[:space:]]*#/ && $3 == "fuse.mergerfs" {
            if (match($4, /category\.create=[^,]+/)) {
                val = substr($4, RSTART, RLENGTH)
                sub(/^category\.create=/, "", val)
                print val
                exit
            }
        }
    ' "$FSTAB_CONFIG"
)"

mkdir -p "${DISK_MOUNTS[@]}" "$STORAGE_MOUNT"

TMP_FILE="$(mktemp)"
trap 'rm -f "$TMP_FILE"' EXIT

# Remove previously managed storage configuration.
awk '
    /^# BEGIN DINOSAUR STORAGE$/ { skip=1; next }
    /^# END DINOSAUR STORAGE$/   { skip=0; next }
    !skip { print }
    END { if (skip) exit 1 }
' /etc/fstab > "$TMP_FILE"

# Remove trailing empty lines.
sed -i -e :a -e '/^\n*$/{$d;N;ba' -e '}' "$TMP_FILE"

# Reject conflicting unmanaged mount entries.
MANAGED_LIST="$(printf '%s\n' "${DISK_MOUNTS[@]}" "$STORAGE_MOUNT" | paste -sd '|' -)"
if awk -v managed="$MANAGED_LIST" '
    BEGIN {
        n = split(managed, arr, "|")
        for (i = 1; i <= n; i++) target[arr[i]] = 1
    }
    $1 !~ /^#/ && NF >= 2 && ($2 in target) { found=1 }
    END { exit !found }
' "$TMP_FILE"; then
    echo "ERROR: Conflicting storage entries in fstab."
    exit 1
fi

# Append managed storage configuration.
{
    printf '\n# BEGIN DINOSAUR STORAGE\n'
    awk '{ print }' "$FSTAB_CONFIG"
    printf '# END DINOSAUR STORAGE\n'
} >> "$TMP_FILE"

# Validate fstab field count.
echo "Validating fstab syntax..."

awk '
    /^[[:space:]]*#/ || NF == 0 { next }
    NF != 6 {
        printf "ERROR: Invalid fstab entry at line %d: %s\n", NR, $0
        invalid=1
    }
    END { exit invalid }
' "$TMP_FILE"

# Verify generated fstab.
echo "Verifying generated fstab..."

findmnt --verify --verbose --tab-file "$TMP_FILE"

# Back up and update system fstab.
if ! cmp -s "$TMP_FILE" /etc/fstab; then
    BACKUP_FILE="/etc/fstab.backup.$(date +%Y%m%d-%H%M%S)"

    cp -a /etc/fstab "$BACKUP_FILE"
    install -m 644 "$TMP_FILE" /etc/fstab

    echo "Backup created: $BACKUP_FILE"
    echo "System fstab updated."
else
    echo "System fstab is already up to date."
fi

# Reload systemd mount units.
systemctl daemon-reload

# Mount physical disks.
echo "Mounting physical disks..."
for mp in "${DISK_MOUNTS[@]}"; do
    unit="$(systemd-escape -p --suffix=mount "$mp")"
    systemctl start "$unit"
done

# Mount or live-sync mergerfs storage pool.
BRANCH_SPEC="$(IFS=:; echo "${DISK_MOUNTS[*]}")"
if mountpoint -q "$STORAGE_MOUNT" && [[ -e "${STORAGE_MOUNT}/.mergerfs" ]]; then
    echo "Syncing live mergerfs pool branches and policy (zero-downtime)..."
    python3 - "${STORAGE_MOUNT}/.mergerfs" "$BRANCH_SPEC" "${CREATE_POLICY:-epmfs}" <<'PY'
import os
import sys

ctrl, desired_branches, desired_policy = sys.argv[1], sys.argv[2], sys.argv[3]

current_raw = os.getxattr(ctrl, "user.mergerfs.branches").decode()
current_list = [b.split("=", 1)[0] for b in current_raw.split(":") if b]
desired_list = [b for b in desired_branches.split(":") if b]

if current_list != desired_list:
    os.setxattr(ctrl, "user.mergerfs.branches", desired_branches.encode())
    updated = os.getxattr(ctrl, "user.mergerfs.branches").decode()
    print(f"Updated live mergerfs branches: {updated}")
else:
    print(f"Live mergerfs branches already match: {current_raw}")

current_policy = os.getxattr(ctrl, "user.mergerfs.category.create").decode()
if desired_policy and current_policy != desired_policy:
    os.setxattr(ctrl, "user.mergerfs.category.create", desired_policy.encode())
    print(f"Updated live mergerfs category.create: {desired_policy}")
else:
    print(f"Live mergerfs category.create: {current_policy}")
PY
else
    echo "Mounting mergerfs storage pool..."
    systemctl start mnt-storage.mount
fi

# Verify mounted storage.
bash "${ROOT_DIR}/scripts/storage/verify-storage.sh"

#!/usr/bin/env bash
set -euo pipefail

usage() {
    cat <<'EOF'
Usage: check-disk.sh <device> [--skip-selftest] [--skip-speed] [--min-mb-s <N>]

Read-only pre-flight health check for a physical disk before adding it to
Dinosaur NAS storage (or when verifying a second-hand drive).

Examples:
  sudo bash scripts/storage/check-disk.sh /dev/disk/by-id/ata-WDC_...
  make storage-check-disk DEV=/dev/disk/by-id/ata-WDC_...
EOF
}

if [[ "${EUID}" -ne 0 ]]; then
    echo "ERROR: Run this script as root." >&2
    exit 1
fi

if [[ $# -lt 1 ]]; then
    usage >&2
    exit 1
fi

DEVICE=""
SKIP_SELFTEST=0
SKIP_SPEED=0
MIN_MB_S=80

while [[ $# -gt 0 ]]; do
    case "$1" in
        -h|--help)
            usage
            exit 0
            ;;
        --skip-selftest)
            SKIP_SELFTEST=1
            shift
            ;;
        --skip-speed)
            SKIP_SPEED=1
            shift
            ;;
        --min-mb-s)
            MIN_MB_S="${2:?Missing value for --min-mb-s}"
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

SMARTCTL="$(command -v smartctl || echo /usr/sbin/smartctl)"
if [[ ! -x "$SMARTCTL" ]]; then
    echo "ERROR: smartctl not found. Install smartmontools." >&2
    exit 1
fi

REAL_DEV="$(readlink -f "$DEVICE")"
DEV_NAME="$(basename "$REAL_DEV")"

echo "=== Dinosaur NAS Disk Pre-Flight Check ==="
echo "Device: $DEVICE ($REAL_DEV)"
lsblk -d -o NAME,SIZE,MODEL,SERIAL,TRAN "$REAL_DEV"
echo ""

TMP_JSON="$(mktemp /tmp/dinosaur-disk-check.XXXXXX.json)"
trap 'rm -f "$TMP_JSON"' EXIT

run_smartctl_json() {
    local out="$1"
    shift
    # smartctl uses exit code bitmasks (e.g. 64/128/192) when error/self-test logs
    # contain historical errors; keep the JSON output even on non-zero exit.
    local rc=0
    "$SMARTCTL" --json "$@" "$REAL_DEV" > "$out" || rc=$?
    if [[ ! -s "$out" ]]; then
        echo "ERROR: smartctl produced no output (exit code $rc)." >&2
        return 1
    fi
    return 0
}

FAILURES=0
WARNINGS=0

if [[ "$SKIP_SELFTEST" -eq 0 ]]; then
    echo "--- Step 1/3: Running SMART Short Self-Test ---"
    if "$SMARTCTL" -t short "$REAL_DEV" >/dev/null 2>&1; then
        POLL_MIN="$(python3 -c '
import json, subprocess, sys
p = subprocess.run([sys.argv[1], "--json", "-c", sys.argv[2]], capture_output=True, text=True)
try:
    d = json.loads(p.stdout)
    m = d.get("ata_smart_data", {}).get("self_test", {}).get("polling_minutes", {}).get("short", 2)
    print(max(1, int(m)))
except Exception:
    print(2)
' "$SMARTCTL" "$REAL_DEV")"
        DEADLINE=$(( $(date +%s) + POLL_MIN * 60 + 90 ))
        echo "Waiting for short self-test (est. ${POLL_MIN} min)..."
        sleep 5
        while true; do
            run_smartctl_json "$TMP_JSON" -c
            IN_PROGRESS="$(python3 -c '
import json, sys
d = json.load(open(sys.argv[1]))
st = d.get("ata_smart_data", {}).get("self_test", {}).get("status", {})
val = st.get("value", 0)
rem = st.get("remaining_percent")
if 240 <= val <= 255:
    print("running:" + str(rem))
else:
    print("done:" + str(st.get("string", "unknown")))
' "$TMP_JSON")"
            if [[ "$IN_PROGRESS" == done:* ]]; then
                echo "Self-test finished: ${IN_PROGRESS#done:}"
                break
            fi
            if [[ "$(date +%s)" -ge "$DEADLINE" ]]; then
                echo "FAIL: SMART short self-test timed out."
                FAILURES=$((FAILURES + 1))
                break
            fi
            sleep 10
        done
    else
        echo "WARN: Could not start SMART short self-test (device may not support it)."
        WARNINGS=$((WARNINGS + 1))
    fi
    echo ""
fi

echo "--- Step 2/3: Inspecting Extended SMART & Device Statistics ---"
run_smartctl_json "$TMP_JSON" -x

SMART_RC=0
python3 - "$TMP_JSON" <<'PY' || SMART_RC=$?
import json
import sys

data = json.load(open(sys.argv[1]))
fails = []
warns = []

model = data.get("model_name", "unknown")
family = data.get("model_family", "unknown")
serial = data.get("serial_number", "unknown")
hours = data.get("power_on_time", {}).get("hours")
cycles = data.get("power_cycle_count")
temp = data.get("temperature", {}).get("current")
speed = data.get("interface_speed", {}).get("current", {}).get("string", "unknown")

print(f"Model:   {model} ({family})")
print(f"Serial:  {serial}")
print(f"Link:    {speed} | Hours: {hours} | Power cycles: {cycles} | Temp: {temp} C")

passed = data.get("smart_status", {}).get("passed")
if passed is not True:
    fails.append(f"SMART overall health failed (passed={passed})")

is_wd = "WDC" in model.upper() or "WESTERN DIGITAL" in family.upper()
attrs = {
    entry["id"]: entry
    for entry in data.get("ata_smart_attributes", {}).get("table", [])
    if "id" in entry
}

for attr_id, label in (
    (5, "Reallocated_Sector_Ct"),
    (197, "Current_Pending_Sector"),
    (198, "Offline_Uncorrectable"),
):
    if attr_id in attrs:
        raw = attrs[attr_id].get("raw", {}).get("value", 0)
        print(f"  SMART {attr_id:3d} {label:24s} = {raw}")
        if raw > 0:
            fails.append(f"SMART {attr_id} ({label}) = {raw} (expected 0)")

if 1 in attrs:
    raw1 = attrs[1].get("raw", {}).get("value", 0)
    print(f"  SMART   1 {'Raw_Read_Error_Rate':24s} = {raw1}")
    if is_wd and raw1 > 0:
        fails.append(f"WD Raw_Read_Error_Rate (ID 1) = {raw1} (expected 0 on WD drives)")

if 199 in attrs:
    raw199 = attrs[199].get("raw", {}).get("value", 0)
    print(f"  SMART 199 {'UDMA_CRC_Error_Count':24s} = {raw199}")
    if raw199 > 0:
        warns.append(f"UDMA_CRC_Error_Count = {raw199} (check SATA cable/backplane)")

err_log = data.get("ata_smart_error_log", {})
ext_errors = err_log.get("extended", {}).get("count", 0)
sum_errors = err_log.get("summary", {}).get("count", 0)
if ext_errors > 0 or sum_errors > 0:
    fails.append(f"SMART error log contains errors (extended={ext_errors}, summary={sum_errors})")

self_log = data.get("ata_smart_self_test_log", {})
for section in ("extended", "standard"):
    table = self_log.get(section, {}).get("table", [])
    if table:
        latest = table[0]
        status = latest.get("status", {})
        print(
            f"  Latest self-test ({section}): "
            f"{latest.get('type', {}).get('string', '?')} -> {status.get('string', '?')}"
        )
        if status.get("passed") is False:
            fails.append(f"Latest SMART self-test failed: {status.get('string')}")
        break

for page in data.get("ata_device_statistics", {}).get("pages", []):
    for row in page.get("table", []):
        name = row.get("name", "")
        val = row.get("value", 0)
        if name in (
            "Read Recovery Attempts",
            "Number of Realloc. Candidate Logical Sectors",
            "Number of Reported Uncorrectable Errors",
            "Number of Interface CRC Errors",
        ):
            print(f"  Stat: {name} = {val}")
            if name in (
                "Number of Realloc. Candidate Logical Sectors",
                "Number of Reported Uncorrectable Errors",
            ) and val > 0:
                fails.append(f"Device statistic '{name}' = {val}")
            elif name == "Read Recovery Attempts" and val > 100:
                warns.append(f"High Read Recovery Attempts = {val}")

for w in warns:
    print(f"WARN: {w}")
for f in fails:
    print(f"FAIL: {f}")

if fails:
    sys.exit(2)
if warns:
    sys.exit(3)
PY

if [[ "$SMART_RC" -eq 2 ]]; then
    FAILURES=$((FAILURES + 1))
elif [[ "$SMART_RC" -eq 3 ]]; then
    WARNINGS=$((WARNINGS + 1))
elif [[ "$SMART_RC" -ne 0 ]]; then
    echo "FAIL: Could not parse SMART output."
    FAILURES=$((FAILURES + 1))
fi
echo ""

if [[ "$SKIP_SPEED" -eq 0 ]]; then
    echo "--- Step 3/3: Sequential Read Benchmark (1 GiB, read-only) ---"
    START_NS="$(date +%s%N)"
    if dd if="$REAL_DEV" of=/dev/null bs=4M count=256 iflag=direct status=none; then
        END_NS="$(date +%s%N)"
        SPEED_RES="$(python3 -c '
import sys
start, end, min_mb = int(sys.argv[1]), int(sys.argv[2]), float(sys.argv[3])
elapsed = max((end - start) / 1e9, 0.001)
mb_s = 1024.0 / elapsed
print(f"{mb_s:.1f} MiB/s ({elapsed:.1f}s)")
if mb_s < min_mb:
    sys.exit(1)
' "$START_NS" "$END_NS" "$MIN_MB_S")" && SPEED_OK=1 || SPEED_OK=0
        echo "Sequential read speed: $SPEED_RES"
        if [[ "$SPEED_OK" -eq 0 ]]; then
            echo "FAIL: Read speed below threshold (${MIN_MB_S} MiB/s)."
            FAILURES=$((FAILURES + 1))
        fi
    else
        echo "FAIL: Read benchmark encountered I/O errors."
        FAILURES=$((FAILURES + 1))
    fi
    echo ""
fi

if dmesg -T 2>/dev/null | tail -n 100 | grep -E "\[$DEV_NAME\]|dev $DEV_NAME" | grep -qiE "I/O error|Medium Error|Unrecovered read error"; then
    echo "FAIL: Recent kernel I/O or Medium Errors detected for $DEV_NAME in dmesg."
    FAILURES=$((FAILURES + 1))
fi

echo "=== Verdict ==="
if [[ "$FAILURES" -gt 0 ]]; then
    echo "RESULT: FAIL ($FAILURES failed check(s), $WARNINGS warning(s)) — DO NOT add this disk to NAS storage."
    exit 1
elif [[ "$WARNINGS" -gt 0 ]]; then
    echo "RESULT: PASS WITH WARNINGS ($WARNINGS warning(s)) — review warnings before deploying."
    exit 0
else
    echo "RESULT: PASS — disk passed SMART, self-test, and read speed checks."
    exit 0
fi

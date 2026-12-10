#!/usr/bin/env bash
set -euo pipefail

python3 - "$@" <<'PY'
import json
import os
import subprocess
import sys
from pathlib import Path


def human_size(num_bytes):
    if not num_bytes:
        return "-"
    val = float(num_bytes)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if val < 1024.0 or unit == "TiB":
            return f"{val:.1f} {unit}" if unit != "B" else f"{int(val)} B"
        val /= 1024.0
    return f"{val:.1f} TiB"


def build_by_id_map():
    by_id_dir = Path("/dev/disk/by-id")
    if not by_id_dir.is_dir():
        return {}

    candidates = {}
    for entry in sorted(by_id_dir.iterdir()):
        name = entry.name
        if "-part" in name:
            continue
        try:
            real = str(entry.resolve())
        except OSError:
            continue
        candidates.setdefault(real, []).append(str(entry))

    preferred = {}
    for real, paths in candidates.items():
        def rank(p):
            base = os.path.basename(p)
            if base.startswith("ata-"):
                return (0, len(base), base)
            if base.startswith("nvme-"):
                return (1, len(base), base)
            if base.startswith("scsi-"):
                return (2, len(base), base)
            if base.startswith("usb-"):
                return (3, len(base), base)
            return (4, len(base), base)

        paths.sort(key=rank)
        preferred[real] = paths[0]

    return preferred


def collect_mounts_and_fs(dev):
    mounts = []
    fstypes = []

    def visit(node):
        for mp in node.get("mountpoints") or []:
            if mp:
                mounts.append(mp)
        fs = node.get("fstype")
        if fs and fs not in fstypes:
            fstypes.append(fs)
        for child in node.get("children") or []:
            visit(child)

    visit(dev)
    return mounts, fstypes


def disk_usage_pct(mountpoint):
    try:
        st = os.statvfs(mountpoint)
        if st.f_blocks == 0:
            return None
        used = (st.f_blocks - st.f_bavail) / st.f_blocks * 100.0
        return f"{used:.0f}%"
    except OSError:
        return None


def smart_summary(real_dev):
    if os.geteuid() != 0:
        return None
    smartctl = "/usr/sbin/smartctl"
    if not os.path.exists(smartctl):
        return None
    try:
        proc = subprocess.run(
            [smartctl, "--json", "-H", "-A", real_dev],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        if not proc.stdout.strip():
            return "ERR"
        data = json.loads(proc.stdout)
        passed = data.get("smart_status", {}).get("passed")
        temp = data.get("temperature", {}).get("current")
        attrs = {
            a["id"]: a.get("raw", {}).get("value", 0)
            for a in data.get("ata_smart_attributes", {}).get("table", [])
            if "id" in a
        }
        model = (data.get("model_name") or "").upper()
        bad = []
        if passed is False:
            bad.append("SMART=FAIL")
        if attrs.get(197, 0) > 0:
            bad.append(f"Pend={attrs[197]}")
        if attrs.get(198, 0) > 0:
            bad.append(f"Unc={attrs[198]}")
        if attrs.get(5, 0) > 0:
            bad.append(f"Realloc={attrs[5]}")
        if "WDC" in model and attrs.get(1, 0) > 0:
            bad.append(f"ReadErr={attrs[1]}")
        t_str = f"{temp}C" if temp is not None else "?C"
        if bad:
            return f"WARN({','.join(bad)} {t_str})"
        return f"OK ({t_str})"
    except Exception:
        return "TIMEOUT"


def main():
    proc = subprocess.run(
        [
            "lsblk",
            "--json",
            "-b",
            "-o",
            "NAME,KNAME,SIZE,MODEL,SERIAL,TRAN,TYPE,FSTYPE,UUID,MOUNTPOINTS",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    data = json.loads(proc.stdout)
    by_id_map = build_by_id_map()
    show_smart = os.geteuid() == 0

    rows = []
    available = []

    for dev in data.get("blockdevices", []):
        if dev.get("type") != "disk":
            continue
        name = dev.get("name", "")
        if name.startswith(("loop", "ram", "zram", "sr")):
            continue

        real_dev = f"/dev/{name}"
        by_id = by_id_map.get(real_dev, real_dev)
        size = human_size(dev.get("size"))
        model = (dev.get("model") or "-").strip()
        serial = (dev.get("serial") or "-").strip()
        mounts, fstypes = collect_mounts_and_fs(dev)
        fs_str = ",".join(fstypes) if fstypes else "-"

        pool_mounts = [m for m in mounts if m.startswith("/mnt/disk")]
        if "/" in mounts or "/boot/efi" in mounts or "/var" in mounts:
            role = "OS (system)"
        elif pool_mounts:
            mp = sorted(pool_mounts)[0]
            pct = disk_usage_pct(mp)
            role = f"POOL ({mp}" + (f" {pct})" if pct else ")")
        elif mounts:
            role = f"MOUNTED ({mounts[0]})"
        else:
            role = "AVAILABLE"
            available.append((name, model, serial, by_id))

        row = [name, size, model, serial, fs_str, role]
        if show_smart:
            row.append(smart_summary(real_dev) or "-")
        row.append(by_id)
        rows.append(row)

    headers = ["DEV", "SIZE", "MODEL", "SERIAL", "FS", "ROLE / MOUNT"]
    if show_smart:
        headers.append("SMART")
    headers.append("BY-ID PATH")

    widths = [len(h) for h in headers]
    for r in rows:
        for i, cell in enumerate(r):
            widths[i] = max(widths[i], len(cell))

    def fmt(cols):
        return "  ".join(c.ljust(widths[i]) for i, c in enumerate(cols))

    print(fmt(headers))
    print("  ".join("-" * w for w in widths))
    for r in rows:
        print(fmt(r))

    if available:
        print("")
        print("Available (unmounted) disks:")
        for name, model, serial, by_id in available:
            print(f"  [{name}] {model} (S/N: {serial})")
            print(f"    Test: make storage-check-disk DEV={by_id}")
            print(f"    Add:  make storage-add-disk   DEV={by_id}")
    else:
        print("")
        print("No unmounted disks available.")


if __name__ == "__main__":
    main()
PY

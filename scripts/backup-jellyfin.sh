#!/usr/bin/env bash
set -euo pipefail

sudo -v

kubectl -n argocd get application jellyfin -o json |
python3 -c '
import json, sys
app = json.load(sys.stdin)
auto = app["spec"].get("syncPolicy", {}).get("automated")
assert auto is None or auto.get("enabled") is False, "Automatic sync enabled"
assert app.get("status", {}).get("operationState", {}).get("phase") not in ("Running", "Terminating"), "Argo CD operation active"
'

PV=$(kubectl -n media get pvc jellyfin-config \
  -o jsonpath='{.spec.volumeName}')

PV_PATH=$(kubectl get pv "$PV" \
  -o jsonpath='{.spec.hostPath.path}')

if [ -z "$PV_PATH" ]; then
    PV_PATH=$(kubectl get pv "$PV" \
      -o jsonpath='{.spec.local.path}')
fi

test -n "$PV_PATH"
sudo test -d "$PV_PATH"

REPLICAS=$(kubectl -n media get deployment jellyfin \
  -o jsonpath='{.spec.replicas}')

test "$REPLICAS" = "1"

BACKUP_DIR=/var/backups/dinolab/jellyfin
BACKUP="$BACKUP_DIR/jellyfin-config-$(date +%Y%m%d-%H%M%S).tar.gz"

sudo install -d -m 700 "$BACKUP_DIR"

trap 'kubectl -n media scale deployment/jellyfin --replicas="$REPLICAS"' EXIT

kubectl -n media scale deployment/jellyfin --replicas=0

for i in $(seq 1 60); do
    ACTIVE=$(kubectl -n media get pods -l app=jellyfin \
      --field-selector='status.phase!=Succeeded,status.phase!=Failed' \
      -o name)

    RUNNING=$(sudo k3s crictl ps --name jellyfin -q)

    if [ -z "$ACTIVE" ] && [ -z "$RUNNING" ]; then
        break
    fi

    sleep 2
done

test -z "$ACTIVE"
test -z "$RUNNING"

echo "PASS: Jellyfin stopped"

sudo install -m 600 /dev/null "$BACKUP.partial"

sudo tar --numeric-owner \
  -czf "$BACKUP.partial" \
  -C "$PV_PATH" .

sudo gzip -t "$BACKUP.partial"
sudo tar -tzf "$BACKUP.partial" >/dev/null

sudo mv "$BACKUP.partial" "$BACKUP"

sudo sh -c 'umask 077; sha256sum "$1" > "$1.sha256"' _ "$BACKUP"

sudo sha256sum -c "$BACKUP.sha256"
sudo ls -lh "$BACKUP"

echo "PASS: Jellyfin backup completed"

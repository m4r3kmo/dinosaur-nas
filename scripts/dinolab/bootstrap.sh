#!/bin/bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"

CONTROL_USER="dinosaur-control"
CONTROL_HOME="/home/dinosaur-control"
AUTHORIZED_KEYS="$CONTROL_HOME/.ssh/authorized_keys"
JELLYFIN_KEY="/etc/dinosaur-control/jellyfin-api-key"

PUBLIC_KEY="${1:-}"
KEY_OPTIONS='restrict,from="192.168.100.33",command="/usr/local/bin/dinosaur-control"'

if [[ "$EUID" -ne 0 ]]; then
    echo "ERROR: Run as root"
    exit 1
fi

if [[ "$(hostname -s)" != "dinosaur" ]]; then
    echo "ERROR: Run on Dinosaur NAS"
    exit 1
fi

# Validate prerequisites before changing the host.

test -x /usr/local/bin/k3s
command -v python3 >/dev/null
command -v ssh-keygen >/dev/null
command -v visudo >/dev/null

systemctl is-active --quiet ssh

bash -n "$ROOT/scripts/dinolab/dinosaur-control"

python3 -c '
import ast, pathlib, sys
ast.parse(pathlib.Path(sys.argv[1]).read_text())
' "$ROOT/scripts/dinolab/dinosaur-power-guard"

visudo -cf \
    "$ROOT/infrastructure/dinolab/dinosaur-control.sudoers"

# The Jellyfin token must be provisioned separately.

if [[ ! -s "$JELLYFIN_KEY" || -L "$JELLYFIN_KEY" ]]; then
    echo "ERROR: Missing or invalid Jellyfin API key file"
    exit 1
fi

case "$(stat -c '%u:%a' "$JELLYFIN_KEY")" in
    0:600|0:400) ;;
    *)
        echo "ERROR: Jellyfin key must be root-owned, mode 600 or 400"
        exit 1
        ;;
esac

# Never follow symlinks in the restricted account paths.

for path in \
    "$CONTROL_HOME" \
    "$CONTROL_HOME/.ssh" \
    "$AUTHORIZED_KEYS"; do

    if [[ -L "$path" ]]; then
        echo "ERROR: Unexpected symlink: $path"
        exit 1
    fi
done

# Prepare and validate the restricted public key.

TMP_KEY="$(mktemp)"
trap 'rm -f "$TMP_KEY"' EXIT

if [[ -n "$PUBLIC_KEY" ]]; then
    ssh-keygen -lf "$PUBLIC_KEY" >/dev/null

    awk '
        NF {
            if (++count != 1 || NF < 2) exit 1
            print $1, $2
        }
        END {
            if (count != 1) exit 1
        }
    ' "$PUBLIC_KEY" > "$TMP_KEY"

    ssh-keygen -lf "$TMP_KEY" >/dev/null

elif [[ -s "$AUTHORIZED_KEYS" ]]; then
    awk -v expected="$KEY_OPTIONS" '
        NF {
            if (++count != 1 || $1 != expected || NF < 3)
                exit 1
            print $2, $3
        }
        END {
            if (count != 1) exit 1
        }
    ' "$AUTHORIZED_KEYS" > "$TMP_KEY"

    ssh-keygen -lf "$TMP_KEY" >/dev/null

else
    echo "ERROR: DinoLab SSH public key is required"
    exit 1
fi

EXPECTED_KEY="$KEY_OPTIONS $(cat "$TMP_KEY")"

# Never replace an existing key silently.

if [[ -e "$AUTHORIZED_KEYS" ]]; then
    CURRENT_KEY="$(awk 'NF {print $1, $2, $3}' "$AUTHORIZED_KEYS")"

    if [[ "$CURRENT_KEY" != "$EXPECTED_KEY" ]]; then
        echo "ERROR: Existing SSH key or restrictions differ"
        exit 1
    fi
fi

# Create or validate the restricted system account.

if ! id "$CONTROL_USER" >/dev/null 2>&1; then
    useradd \
        --no-create-home \
        --user-group \
        --home-dir "$CONTROL_HOME" \
        --shell /bin/bash \
        "$CONTROL_USER"

    passwd -l "$CONTROL_USER"
fi

ACCOUNT="$(getent passwd "$CONTROL_USER")"

test "$(cut -d: -f6 <<< "$ACCOUNT")" = "$CONTROL_HOME"
test "$(cut -d: -f7 <<< "$ACCOUNT")" = "/bin/bash"

test "$(passwd -S "$CONTROL_USER" | awk '{print $2}')" = "L"

install -d -o root -g root -m 0755 \
    "$CONTROL_HOME" \
    "$CONTROL_HOME/.ssh"

# Install the public key only if it does not already exist.

if [[ ! -e "$AUTHORIZED_KEYS" ]]; then
    install -o root -g root -m 0644 /dev/null "$AUTHORIZED_KEYS"
    printf '%s\n' "$EXPECTED_KEY" > "$AUTHORIZED_KEYS"
fi

chown root:root "$AUTHORIZED_KEYS"
chmod 0644 "$AUTHORIZED_KEYS"

# Install the management scripts.

install -o root -g root -m 0755 \
    "$ROOT/scripts/dinolab/dinosaur-control" \
    /usr/local/bin/dinosaur-control

install -o root -g root -m 0755 \
    "$ROOT/scripts/dinolab/dinosaur-power-guard" \
    /usr/local/sbin/dinosaur-power-guard

install -o root -g root -m 0440 \
    "$ROOT/infrastructure/dinolab/dinosaur-control.sudoers" \
    /etc/sudoers.d/dinosaur-control

visudo -c

echo "PASS: DinoLab restricted SSH configuration"
echo "PASS: DinoLab Power Guard installed"
echo "PASS: DinoLab bootstrap completed"

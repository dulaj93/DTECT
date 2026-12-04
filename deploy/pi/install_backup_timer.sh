#!/bin/bash
# Install the daily data backup timer without starting or enabling the app.
set -eu

if [ "$(id -u)" -ne 0 ]; then
    echo "Run with sudo: sudo bash deploy/pi/install_backup_timer.sh [mount point]" >&2
    exit 1
fi

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
PI_USER="$(systemctl show --property=User --value dtect.service 2>/dev/null || true)"
PI_USER="${PI_USER:-${SUDO_USER:-pi}}"
if [ "$#" -gt 0 ] || [ ! -f "$ROOT/data/windows-backup.json" ]; then
    BACKUP_MOUNT="${1:-/mnt/dtect-backups}"
    if [[ "$BACKUP_MOUNT" != /* || "$BACKUP_MOUNT" = / ]] || ! mountpoint -q -- "$BACKUP_MOUNT"; then
        echo "Save a Windows destination in D-TECT Backups or mount backup storage at $BACKUP_MOUNT first." >&2
        exit 1
    fi
    if ! runuser -u "$PI_USER" -- test -w "$BACKUP_MOUNT"; then
        echo "$PI_USER needs write access to the mounted storage at $BACKUP_MOUNT." >&2
        exit 1
    fi
    tmp="$(mktemp)"
    trap 'rm -f "$tmp"' EXIT
    printf '%s\n' "$BACKUP_MOUNT" > "$tmp"
    install -o "$PI_USER" -m 600 "$tmp" "$ROOT/config/backup-mount.txt"
fi

cat > /etc/systemd/system/dtect-backup.service << EOF
[Unit]
Description=D-TECT daily data recovery copy
After=network-online.target

[Service]
Type=oneshot
User=$PI_USER
WorkingDirectory=$ROOT
Environment="PYTHONPATH=$ROOT/backend"
ExecStart="$ROOT/.venv/bin/python" -m dtect.backup_daily
UMask=0077
EOF

cat > /etc/systemd/system/dtect-backup.timer << 'EOF'
[Unit]
Description=Check for a D-TECT daily data backup

[Timer]
OnCalendar=*-*-* *:15:00
Persistent=true

[Install]
WantedBy=timers.target
EOF

systemctl daemon-reload
systemctl enable --now dtect-backup.timer
systemctl start dtect-backup.service
echo "Daily backup timer installed. Open Backups in D-TECT to check the destination."

#!/bin/bash
# Installs the `dtect` maintenance command and the one sudo rule the app needs.
# Called by setup_pi.sh and `dtect update`:   bash install_dtect_command.sh <project dir> <user>
set -e

ROOT="$1"
PI_USER="$2"
[ -n "$ROOT" ] && [ -n "$PI_USER" ] || { echo "usage: install_dtect_command.sh <project dir> <user>"; exit 1; }

# Root-owned copy (not a link into the repo), so the sudo rule can't be widened by editing files.
TMP="$(mktemp)"
RULE="$(mktemp)"
trap 'rm -f "$TMP" "$RULE"' EXIT
sed -e "s|@ROOT@|$ROOT|" -e "s|@PI_USER@|$PI_USER|" "$ROOT/deploy/pi/dtect.sh" > "$TMP"

# Let the app exit the kiosk or power off with these exact commands.
echo "$PI_USER ALL=(root) NOPASSWD: /usr/local/bin/dtect terminal, /usr/local/bin/dtect poweroff" > "$RULE"
if ! visudo -cf "$RULE" >/dev/null; then
    echo "The D-TECT sudo rule failed validation. Exit to Raspberry Pi and System shutdown require it." >&2
    exit 1
fi
install -o root -g root -m 755 "$TMP" /usr/local/bin/dtect
install -o root -g root -m 440 "$RULE" /etc/sudoers.d/dtect

#!/bin/bash
# Installs the `dtect` maintenance command and the one sudo rule the app needs.
# Called by setup_pi.sh and `dtect update`:   bash install_dtect_command.sh <project dir> <user>
set -e

ROOT="$1"
PI_USER="$2"
[ -n "$ROOT" ] && [ -n "$PI_USER" ] || { echo "usage: install_dtect_command.sh <project dir> <user>"; exit 1; }

# Root-owned copy (not a link into the repo), so the sudo rule can't be widened by editing files.
TMP="$(mktemp)"
sed -e "s|@ROOT@|$ROOT|" -e "s|@PI_USER@|$PI_USER|" "$ROOT/deploy/pi/dtect.sh" > "$TMP"
install -o root -g root -m 755 "$TMP" /usr/local/bin/dtect
rm -f "$TMP"

# Let the app's Service page leave the kiosk ("Exit to terminal") — that command only.
RULE="$(mktemp)"
echo "$PI_USER ALL=(root) NOPASSWD: /usr/local/bin/dtect terminal" > "$RULE"
if visudo -cf "$RULE" >/dev/null; then
    install -o root -g root -m 440 "$RULE" /etc/sudoers.d/dtect
else
    echo "  WARNING: sudo rule failed validation — Exit to terminal button disabled"
fi
rm -f "$RULE"

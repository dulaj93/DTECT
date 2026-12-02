#!/bin/bash
# ─────────────────────────────────────────────────────────────────────────────
# D-TECT — turn the Raspberry Pi into a development machine (VS Code on the Pi)
#
#   sudo bash deploy/pi/setup_dev.sh
#
#   * turns the kiosk OFF for good (normal desktop and console login come back)
#   * installs VS Code, Node.js (to build the frontend) and git
#   * installs the frontend packages and the Python test tools
#   * keeps the dtect background service: the app still runs at http://localhost:8000
#     after boot. VS Code (F5) stops it while you run/debug the app yourself.
#
# Run setup_pi.sh first (Python environment, USB rules, service).
# Needs Raspberry Pi OS **with desktop** for VS Code.
# ─────────────────────────────────────────────────────────────────────────────
set -e

if [ "$(id -u)" -ne 0 ]; then
    echo "Please run as root:  sudo bash deploy/pi/setup_dev.sh"
    exit 1
fi

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
PI_USER="${SUDO_USER:-pi}"

echo "============================================"
echo " D-TECT — development setup"
echo " Project : $ROOT"
echo " User    : $PI_USER"
echo "============================================"

echo "[1/5] Kiosk off..."
if systemctl list-unit-files dtect-kiosk.service >/dev/null 2>&1; then
    systemctl disable dtect-kiosk.service >/dev/null 2>&1 || true
fi
systemctl enable getty@tty1.service >/dev/null 2>&1 || true
for CMDLINE in /boot/firmware/cmdline.txt /boot/cmdline.txt; do
    [ -f "$CMDLINE" ] && sed -i 's/ *systemd\.unit=multi-user\.target//' "$CMDLINE"
done
systemctl set-default graphical.target >/dev/null    # boot to the desktop (if installed)

echo "[2/5] VS Code, Node.js, git..."
apt-get update -qq
apt-get install -y git nodejs npm
if ! apt-get install -y code; then
    echo "      WARNING: VS Code ('code') could not be installed from the Raspberry Pi repository."
fi

echo "[3/5] Frontend packages (npm ci)..."
sudo -u "$PI_USER" -H bash -c "cd '$ROOT/frontend' && npm ci --no-audit --no-fund"

echo "[4/5] Python packages (incl. pytest)..."
if [ ! -x "$ROOT/.venv/bin/python" ]; then
    sudo -u "$PI_USER" python3 -m venv "$ROOT/.venv"
fi
sudo -u "$PI_USER" -H "$ROOT/.venv/bin/pip" install -r "$ROOT/backend/requirements.txt" -q

echo "[5/5] Checking for a desktop..."
DESKTOP_OK=yes
if ! systemctl list-unit-files 2>/dev/null | grep -qE '^(lightdm|gdm3?|sddm)\.service'; then
    DESKTOP_OK=no
fi

echo ""
echo "============================================"
echo " Development setup done."
echo ""
echo " Open the project:   code $ROOT"
echo " Run the app:        F5  (bench or simulator) - stops the background service first"
echo " Background app:     http://localhost:8000   (sudo systemctl restart dtect)"
echo " Frontend changes:   Terminal > Run Task > 'D-TECT: build frontend into the app'"
echo ""
if [ "$DESKTOP_OK" = no ]; then
    echo " NOTE: no desktop found. VS Code needs Raspberry Pi OS with desktop:"
    echo "       re-flash with 'Raspberry Pi OS (64-bit)' (not Lite), or"
    echo "       sudo apt install raspberrypi-ui-mods   (then reboot)"
    echo ""
fi
echo " Reboot now to leave the kiosk:  sudo reboot"
echo "============================================"

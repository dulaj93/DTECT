#!/bin/bash
# ─────────────────────────────────────────────────────────────────────────────
# D-TECT — Raspberry Pi setup (backend service)
#
#   sudo bash deploy/pi/setup_pi.sh
#
# Installs system packages, USB permissions (meters + controller), a Python
# virtualenv with the backend requirements, and the dtect.service systemd unit
# that starts the app on boot at http://<pi>:8000.
# Then, for the touchscreen kiosk:  sudo bash deploy/pi/setup_kiosk.sh
# ─────────────────────────────────────────────────────────────────────────────
set -e

if [ "$(id -u)" -ne 0 ]; then
    echo "Please run as root:  sudo bash deploy/pi/setup_pi.sh"
    exit 1
fi

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
PI_USER="${SUDO_USER:-pi}"

echo "============================================"
echo " D-TECT — Raspberry Pi setup"
echo " Project : $ROOT"
echo " User    : $PI_USER"
echo "============================================"

echo "[1/5] System packages..."
apt-get update -qq
# libhidapi-hidraw0 = USB-HID backend for the UNI-T UT61B+ meters
apt-get install -y python3-venv python3-pip libhidapi-hidraw0 curl

echo "[2/5] USB permissions..."
usermod -aG dialout "$PI_USER"                       # Arduino Mega serial port
cp "$ROOT/deploy/pi/99-unit-dmm.rules" /etc/udev/rules.d/99-unit-dmm.rules
udevadm control --reload-rules && udevadm trigger
echo "      (re-plug the meters once so the new rule applies)"

echo "[3/5] Python virtualenv..."
sudo -u "$PI_USER" python3 -m venv "$ROOT/.venv"
sudo -u "$PI_USER" "$ROOT/.venv/bin/pip" install --upgrade pip -q
sudo -u "$PI_USER" "$ROOT/.venv/bin/pip" install -r "$ROOT/backend/requirements.txt" -q

echo "[4/5] Settings..."
if [ ! -f "$ROOT/config/settings.json" ]; then
    sudo -u "$PI_USER" cp "$ROOT/config/settings.example.json" "$ROOT/config/settings.json"
    echo "      config/settings.json created — set meter serials in the app (Settings)"
fi

echo "[5/5] systemd service..."
cat > /etc/systemd/system/dtect.service << EOF
[Unit]
Description=D-TECT transformer test bench
After=network.target

[Service]
Type=simple
User=$PI_USER
WorkingDirectory=$ROOT
ExecStart=$ROOT/.venv/bin/python -m uvicorn dtect.main:app --app-dir $ROOT/backend --host 0.0.0.0 --port 8000
Restart=on-failure
RestartSec=3
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable dtect
systemctl restart dtect

echo "      maintenance command: dtect (update, terminal, kiosk-on/off)"
bash "$ROOT/deploy/pi/install_dtect_command.sh" "$ROOT" "$PI_USER"

IP=$(hostname -I 2>/dev/null | awk '{print $1}')
echo ""
echo "============================================"
echo " Done. D-TECT runs at  http://${IP:-localhost}:8000"
echo ""
echo " Status : sudo systemctl status dtect"
echo " Logs   : journalctl -u dtect -f"
echo " Kiosk  : sudo bash deploy/pi/setup_kiosk.sh"
echo " Update : dtect update        Maintenance: dtect terminal / dtect kiosk-off"
echo ""
echo " Log out/in (or reboot) once so serial access (dialout) applies."
echo "============================================"

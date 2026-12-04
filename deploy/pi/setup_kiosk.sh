#!/bin/bash
# ─────────────────────────────────────────────────────────────────────────────
# D-TECT — Kiosk setup for Raspberry Pi
#
# Turns the Pi into a single-purpose appliance: on boot it goes straight into a
# locked, fullscreen browser showing ONLY the D-TECT web app. No desktop, no tabs,
# no address bar, no way to browse elsewhere.
#
# Run ONCE on the Pi, as root:
#     sudo bash deploy/pi/setup_kiosk.sh                 # Chromium kiosk (default, safe)
#     sudo KIOSK_BROWSER=cog bash deploy/pi/setup_kiosk.sh   # lighter WPE WebKit engine
#
# Best on Raspberry Pi OS **Lite** (no desktop) so tty1 is free for the kiosk.
# Requires the backend service (dtect.service) — install it first with:
#     sudo bash deploy/pi/setup_pi.sh
# ─────────────────────────────────────────────────────────────────────────────
set -e

if [ "$(id -u)" -ne 0 ]; then
    echo "Please run as root:  sudo bash deploy/pi/setup_kiosk.sh"
    exit 1
fi

INSTALL_DIR="$(cd "$(dirname "$0")" && pwd)"   # deploy/pi
PI_USER="${SUDO_USER:-pi}"
PI_UID="$(id -u "$PI_USER")"
KIOSK_BROWSER="${KIOSK_BROWSER:-chromium}"   # chromium (default) | cog | auto
KIOSK_URL="${KIOSK_URL:-http://localhost:8000}"

echo "============================================"
echo " D-TECT — Kiosk Setup"
echo " Install dir : $INSTALL_DIR"
echo " Kiosk user  : $PI_USER (uid $PI_UID)"
echo " Browser     : $KIOSK_BROWSER"
echo " URL         : $KIOSK_URL"
echo "============================================"

# ── 1. Install the kiosk compositor + browser ────────────────────────────────
echo "[1/4] Installing packages..."
apt-get update -qq
# cage = minimal single-app Wayland kiosk compositor; seatd/dbus for the seat.
apt-get install -y cage seatd dbus curl
case "$KIOSK_BROWSER" in
    cog)      apt-get install -y cog || { echo "  cog unavailable — falling back to Chromium"; apt-get install -y chromium-browser || apt-get install -y chromium; KIOSK_BROWSER=chromium; } ;;
    auto)     apt-get install -y cog || true; apt-get install -y chromium-browser || apt-get install -y chromium || true ;;
    *)        apt-get install -y chromium-browser || apt-get install -y chromium ;;
esac
systemctl enable seatd >/dev/null 2>&1 || true

chmod +x "$INSTALL_DIR/dtect-kiosk.sh"

# ── 2. Disable console/screen blanking (kiosk should never sleep) ─────────────
echo "[2/4] Disabling screen blanking..."
for CMDLINE in /boot/firmware/cmdline.txt /boot/cmdline.txt; do
    if [ -f "$CMDLINE" ] && ! grep -q "consoleblank=0" "$CMDLINE"; then
        sed -i 's/$/ consoleblank=0/' "$CMDLINE" || true
        break
    fi
done

# ── 3. Install the kiosk systemd service ──────────────────────────────────────
echo "[3/4] Installing dtect-kiosk.service..."
SERVICE_FILE="/etc/systemd/system/dtect-kiosk.service"
cat > "$SERVICE_FILE" << EOF
[Unit]
Description=D-TECT Kiosk (fullscreen locked browser)
# Start after the backend and the login/seat services are ready.
After=dtect.service systemd-user-sessions.service seatd.service systemd-logind.service dbus.socket
Wants=dtect.service dbus.socket systemd-logind.service
# Take tty1 over from the console login prompt (otherwise the kiosk waits forever for it).
Conflicts=getty@tty1.service
After=getty@tty1.service
ConditionPathExists=/dev/tty1

[Service]
Type=simple
User=$PI_USER
# A real login session so XDG_RUNTIME_DIR / seat access are set up (pam_systemd).
PAMName=login
TTYPath=/dev/tty1
TTYReset=yes
TTYVHangup=yes
TTYVTDisallocate=yes
StandardInput=tty-fail
StandardOutput=journal
StandardError=journal
UtmpIdentifier=tty1
UtmpMode=user
Environment=XDG_RUNTIME_DIR=/run/user/$PI_UID
Environment=KIOSK_BROWSER=$KIOSK_BROWSER
Environment=KIOSK_URL=$KIOSK_URL
# cage runs our launcher as its single fullscreen client.
ExecStart=/usr/bin/cage -- $INSTALL_DIR/dtect-kiosk.sh
Restart=always
RestartSec=3

[Install]
WantedBy=graphical.target
EOF

# ── 4. Boot to the kiosk ──────────────────────────────────────────────────────
echo "[4/4] Enabling boot-to-kiosk..."
# Boot to the multi-user (console) target; the service grabs tty1 for the kiosk.
systemctl set-default graphical.target >/dev/null 2>&1 || systemctl set-default multi-user.target
systemctl daemon-reload
# Undo the SD-card maintenance trick if it was used (it would stop the kiosk from booting).
for CMDLINE in /boot/firmware/cmdline.txt /boot/cmdline.txt; do
    [ -f "$CMDLINE" ] && sed -i 's/ *systemd\.unit=multi-user\.target//' "$CMDLINE"
done
# Enable everything BEFORE anything touches tty1: when this script is run on the Pi's own
# screen (tty1), taking tty1 over ends this login session and this script with it.
systemctl enable dtect-kiosk.service
# The kiosk owns tty1 at boot; for maintenance use the app's Service → Exit to terminal.
systemctl disable getty@tty1.service >/dev/null 2>&1 || true

echo ""
echo "============================================"
echo " Kiosk installed."
echo ""
echo " Status : sudo systemctl status dtect-kiosk"
echo " Logs   : journalctl -u dtect-kiosk -f"
echo " Stop   : sudo systemctl stop dtect-kiosk"
echo " Disable: sudo systemctl disable dtect-kiosk"
echo ""
echo " Switch engine later, e.g. to the lighter WPE browser:"
echo "   sudo KIOSK_BROWSER=cog bash deploy/pi/setup_kiosk.sh"
echo ""
echo " Exit the kiosk to a console:  app → Service (Maintenance or Admin) → Exit to terminal"
echo "                               (or from a console: dtect terminal)"
echo ""
echo " Starting the kiosk now — if you are on the Pi's screen it switches to the app."
echo "============================================"
sleep 2

# Last action: queue the kiosk start in systemd (--no-block). Its Conflicts= stops the tty1
# login prompt; that may end this session, but the start is already queued and completes.
systemctl restart --no-block dtect-kiosk.service || true

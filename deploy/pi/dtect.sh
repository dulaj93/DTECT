#!/bin/bash
# ─────────────────────────────────────────────────────────────────────────────
# D-TECT maintenance command — installed as /usr/local/bin/dtect by setup_pi.sh
#
#   dtect status            what is running, installed version, address
#   dtect update [file]     install an update from a USB stick (dtect-update-*.tar.gz)
#   dtect rollback          go back to the version before the last update
#   dtect terminal          stop the app and switch to the Pi login prompt
#   dtect kiosk             start the kiosk now
#   dtect kiosk-on          boot into the kiosk (normal production mode)
#   dtect kiosk-off         boot to the login prompt (maintenance mode)
#   dtect poweroff          shut down the system
#
# No network or GitHub credentials are needed on the Pi: updates are built on the
# PC (deploy\windows\make_update.ps1) and carried over on a USB stick.
# The app uses a limited sudo rule for `dtect terminal` and `dtect poweroff`.
# ─────────────────────────────────────────────────────────────────────────────
set -e

ROOT="@ROOT@"          # filled in by install_dtect_command.sh
PI_USER="@PI_USER@"
BACKUPS=/var/backups/dtect
USB_MNT=/mnt/dtect-usb
CODE_DIRS="backend deploy docs firmware frontend tools"

# Everything below needs root; re-run through sudo when called as a normal user.
if [ "$(id -u)" -ne 0 ]; then
    exec sudo "$0" "$@"
fi

die() { echo "ERROR: $*" >&2; exit 1; }

version() {
    if [ -f "$ROOT/RELEASE" ]; then head -1 "$ROOT/RELEASE"
    else sudo -u "$PI_USER" git -C "$ROOT" log -1 --format='%h %s (%cd)' --date=short 2>/dev/null || echo unknown
    fi
}

clear_boot_override() {
    for f in /boot/firmware/cmdline.txt /boot/cmdline.txt; do
        [ -f "$f" ] && sed -i -e 's/ *systemd\.unit=multi-user\.target//' \
            -e 's/ *systemd\.mask=dtect-kiosk\.service//' "$f"
    done
    return 0
}

show_tty1() {
    # Put the login prompt on the screen and switch the display to it.
    systemctl start getty@tty1.service
    chvt 1 2>/dev/null || true
}

stop_kiosk() {
    systemctl stop dtect-kiosk.service dtect.service
    show_tty1
}

start_kiosk() {
    # Must be the LAST thing a command does. Typed on the Pi's screen (tty1), handing tty1 to
    # the kiosk ends this login session — and this script. --no-block queues the start in
    # systemd first; the kiosk's Conflicts= then stops the tty1 login prompt by itself.
    echo "Starting the kiosk..."
    sleep 1
    systemctl start --no-block dtect-kiosk.service
}

restart_app() {
    systemctl restart dtect
    if systemctl is-active --quiet dtect-kiosk; then systemctl restart dtect-kiosk; fi
}

reinstall_command() {   # after the app is running again; a failure here must not stop the app
    if [ -f "$ROOT/deploy/pi/install_dtect_command.sh" ]; then
        bash "$ROOT/deploy/pi/install_dtect_command.sh" "$ROOT" "$PI_USER" \
            || echo "      WARNING: could not refresh the dtect command (the app is running)"
    fi
}

# Copy a D-TECT tree ($1) over the installation.
# Code is replaced; the bench's own data is kept: config/settings.json, data/ (results),
# .venv/, and recipes/ (new recipes are added, existing ones are never overwritten).
apply_tree() {
    local SRC="$1" d f
    rm -f "$ROOT/RELEASE"
    for d in $CODE_DIRS; do
        rm -rf "${ROOT:?}/$d"
        [ -d "$SRC/$d" ] && cp -a "$SRC/$d" "$ROOT/"
    done
    find "$SRC" -maxdepth 1 -type f -exec cp -a {} "$ROOT/" \;
    mkdir -p "$ROOT/config" "$ROOT/recipes"
    [ -f "$SRC/config/settings.example.json" ] && cp -a "$SRC/config/settings.example.json" "$ROOT/config/"
    for f in "$SRC"/recipes/*; do
        [ -e "$f" ] && [ ! -e "$ROOT/recipes/$(basename "$f")" ] && cp -a "$f" "$ROOT/recipes/"
    done
    chown -R "$PI_USER:" "$ROOT"
}

backup_now() {
    mkdir -p "$BACKUPS"
    local f="$BACKUPS/dtect-$(date +%Y%m%d-%H%M%S).tar.gz"
    tar czf "$f" -C "$ROOT" --exclude=./.venv --exclude=./data --exclude=./.git \
        --exclude=./frontend/node_modules --exclude=./.pytest_cache .
    ls -1t "$BACKUPS"/dtect-* | tail -n +6 | xargs -r rm -f     # keep the last 5
    echo "$f"
}

restore_backup() {   # $1 = backup archive
    local STAGE; STAGE="$(mktemp -d)"
    tar xzf "$1" -C "$STAGE"
    apply_tree "$STAGE"
    rm -rf "$STAGE"
}

# Find the newest dtect-update-*.tar.gz on a USB stick; copies it to /tmp and prints its path.
find_usb_update() {
    local found="" disk part f
    # Sticks already mounted (desktop images auto-mount under /media)
    for f in /media/*/*/dtect-update-*.tar.gz /media/*/dtect-update-*.tar.gz; do
        [ -f "$f" ] && found="$f"
    done
    if [ -z "$found" ]; then
        mkdir -p "$USB_MNT"
        for disk in $(lsblk -dpno NAME,TRAN | awk '$2=="usb"{print $1}'); do
            for part in $(lsblk -lpno NAME,FSTYPE "$disk" | awk 'NF==2{print $1}'); do
                mount -o ro "$part" "$USB_MNT" 2>/dev/null || continue
                f="$(ls -1 "$USB_MNT"/dtect-update-*.tar.gz 2>/dev/null | sort | tail -1)"
                if [ -n "$f" ]; then
                    cp "$f" /tmp/ && found="/tmp/$(basename "$f")"
                fi
                umount "$USB_MNT" || true
                [ -n "$found" ] && break 2
            done
        done
    else
        cp "$found" /tmp/ && found="/tmp/$(basename "$found")"
    fi
    echo "$found"
}

case "${1:-status}" in
    status)
        echo "Backend (dtect)  : $(systemctl is-active dtect)  [boot: $(systemctl is-enabled dtect 2>/dev/null || true)]"
        echo "Kiosk            : $(systemctl is-active dtect-kiosk)  [boot: $(systemctl is-enabled dtect-kiosk 2>/dev/null || true)]"
        echo "Version          : $(version)"
        echo "Address          : http://$(hostname -I | awk '{print $1}'):8000"
        ;;

    update)
        BUNDLE="${2:-}"
        if [ -z "$BUNDLE" ]; then
            echo "Looking for dtect-update-*.tar.gz on the USB stick..."
            BUNDLE="$(find_usb_update)"
            [ -n "$BUNDLE" ] || die "no dtect-update-*.tar.gz found. Copy it to the root of a FAT32/exFAT USB stick and plug it in."
        fi
        [ -f "$BUNDLE" ] || die "file not found: $BUNDLE"
        echo "Update file : $(basename "$BUNDLE")"

        STAGE="$(mktemp -d)"
        trap 'rm -rf "$STAGE"' EXIT
        tar xzf "$BUNDLE" -C "$STAGE" || die "the update file is damaged (re-copy it to the stick)"
        SRC="$STAGE/dtect"
        [ -f "$SRC/RELEASE" ] && [ -f "$SRC/backend/dtect/main.py" ] || die "this is not a D-TECT update file"
        echo "Installed   : $(version)"
        echo "New version : $(head -1 "$SRC/RELEASE")"

        if systemctl is-active --quiet dtect; then
            status=$(curl -sf http://localhost:8000/api/health) || die "cannot check whether the station is busy"
            if [[ "$status" != *'"station_busy"'* ]]; then
                status=$(curl -sf http://localhost:8000/api/run) || die "cannot check the running station"
            fi
            if grep -Eq '"station_busy": *true|"state": *"(confirm|running)"' <<< "$status"; then
                die "a test is pending or running — finish or stop it first"
            fi
        fi

        echo "[1/4] Backing up the current version..."
        BK="$(backup_now)"
        echo "      $BK"
        OLD_REQ="$(cat "$ROOT/backend/requirements.txt" 2>/dev/null || true)"

        echo "[2/4] Installing..."
        systemctl stop dtect
        apply_tree "$SRC"

        echo "[3/4] Python packages..."
        if [ "$OLD_REQ" != "$(cat "$ROOT/backend/requirements.txt")" ]; then
            pip_source=()
            if [ -d "$SRC/wheelhouse" ]; then
                pip_source=(--no-index --find-links "$SRC/wheelhouse")
            elif [ -d "$ROOT/wheelhouse" ]; then
                pip_source=(--no-index --find-links "$ROOT/wheelhouse")
            fi
            if ! sudo -u "$PI_USER" -H "$ROOT/.venv/bin/pip" install "${pip_source[@]}" -r "$ROOT/backend/requirements.txt" -q; then
                echo "      Package install failed — restoring the previous version."
                restore_backup "$BK"
                restart_app
                die "update not installed; the previous version is running again"
            fi
        else
            echo "      unchanged"
        fi

        echo "[4/4] Restarting..."
        restart_app
        reinstall_command
        echo ""
        echo "Updated to: $(version)"
        echo "Not happy?  dtect rollback"
        ;;

    rollback)
        BK="$(ls -1t "$BACKUPS"/dtect-*.tar.gz 2>/dev/null | head -1)"
        [ -n "$BK" ] || die "no backup found in $BACKUPS"
        echo "Restoring $(basename "$BK")  (recipes and results are kept as they are)"
        systemctl stop dtect
        restore_backup "$BK"
        mv "$BK" "$BK.used"          # so a second rollback goes one step further back
        restart_app
        reinstall_command
        echo "Now running: $(version)"
        ;;

    terminal)
        [ "$#" -eq 1 ] || die "usage: dtect terminal"
        # Run outside the backend's service so it can stop that service cleanly.
        exec /usr/bin/systemd-run --quiet --unit=dtect-return-to-pi --on-active=3s \
            /usr/local/bin/dtect terminal-now
        ;;

    terminal-now)
        [ "$#" -eq 1 ] || die "usage: dtect terminal-now"
        stop_kiosk
        ;;

    poweroff)
        [ "$#" -eq 1 ] || die "usage: dtect poweroff"
        # Allow the request to finish before systemd stops the app and kiosk.
        exec /usr/bin/systemd-run --quiet --unit=dtect-poweroff --on-active=3s \
            /usr/bin/systemctl --no-block poweroff
        ;;

    kiosk)
        start_kiosk
        ;;

    kiosk-on)
        clear_boot_override
        systemctl set-default multi-user.target
        systemctl enable dtect-kiosk.service
        systemctl disable getty@tty1.service 2>/dev/null || true
        echo "Kiosk on: the Pi boots into D-TECT."
        start_kiosk
        ;;

    kiosk-off)
        systemctl disable dtect-kiosk.service dtect.service
        systemctl enable getty@tty1.service
        if systemctl cat display-manager.service >/dev/null 2>&1; then
            systemctl set-default graphical.target
        else
            systemctl set-default multi-user.target
        fi
        stop_kiosk
        echo "Kiosk and automatic D-TECT startup disabled. Back on: dtect kiosk-on"
        ;;

    *)
        sed -n '5,12p' "$0" | sed 's/^# \{0,1\}//'
        exit 1
        ;;
esac

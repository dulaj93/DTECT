# D-TECT on Raspberry Pi — production kiosk setup and maintenance

> Developing on the Pi with VS Code instead? See [raspberry-pi-dev.md](raspberry-pi-dev.md).

**Production rule: the Pi never holds GitHub (or any personal) credentials.**
Code lives in GitHub and is edited on the PC. The Pi receives new versions on a
**USB stick** as a single update file made from a Git commit, so every bench version
matches a commit.

```
PC (Git, GitHub) ──make_update.ps1──▶ dtect-update-….tar.gz ──USB stick──▶ Pi: dtect update
```

What stays on the Pi and is never touched by an update: `config/settings.json`,
`data/` (results), the Python environment, and recipes edited on the bench
(an update only *adds* new recipes; it never overwrites existing ones).

---

## 1. New Pi — first install

Needs internet once (for system and Python packages), but no credentials.

1. **SD card:** flash **Raspberry Pi OS Lite (64-bit)** with Raspberry Pi Imager.
   In *OS customisation* set hostname (e.g. `dtect-1`), username/password, Wi-Fi or
   Ethernet, timezone.
2. **PC:** make the update file (see section 3) and copy it to a FAT32/exFAT USB stick.
3. **Pi** (keyboard + screen), with the stick plugged in:

   ```bash
   sudo mount /dev/sda1 /mnt
   tar xzf /mnt/dtect-update-*.tar.gz -C ~ && mv ~/dtect ~/DTECT
   sudo umount /mnt
   cd ~/DTECT
   sudo bash deploy/pi/setup_pi.sh      # packages, USB rules, Python, service, dtect command
   sudo bash deploy/pi/setup_kiosk.sh   # LAST step: the screen switches to the app
   ```

   Run `setup_kiosk.sh` last. On the Pi's own screen it ends your login and switches to the
   app (and the Pi boots into the app from now on).

4. In the app: sign in as a Maintenance or Administrator user and check the V1/V2 meter serials in **Settings**. See [account setup](production-workflow.md).

The Arduino firmware (`firmware/dtect_controller`) is flashed from the PC with the
Arduino IDE.

## 2. Maintenance on the bench (no PC, no SSH)

**System shutdown:** finish or cancel the test, then select **System shutdown**
next to **Sign out** in the bench browser and confirm. The controller turns off
the A14 relay before D-TECT requests OS shutdown. The button is available to
Operator, Maintenance and Admin accounts. Wait for Raspberry Pi OS to finish
shutting down before switching off the external power.

On an existing installation updated directly from Git, refresh the maintenance
command and its sudo rule. From the repo root, run this as the Pi user that runs D-TECT:

```bash
sudo bash deploy/pi/install_dtect_command.sh "$PWD" "$(id -un)"
```

**Stop D-TECT and leave the kiosk:** app → **Service** while signed in as Maintenance or Admin → **Exit to terminal** → log in. This stops the backend and the fullscreen browser. Boot settings stay as configured.
(Only shown on the Pi. A reboot always returns to the kiosk.)

Then use the `dtect` command:

| Command | What it does |
|---|---|
| `dtect status` | what is running, installed version, address |
| `dtect update` | install the newest update file from the plugged-in USB stick |
| `dtect rollback` | go back to the version before the last update |
| `dtect kiosk` | back to the app now |
| `dtect kiosk-off` | boot to the login prompt from now on (long maintenance) |
| `dtect kiosk-on` | boot into the app again (production) |

## 3. Making an update (PC)

```powershell
cd frontend; npm run build; cd ..      # only if frontend/ changed
git add -A
git commit -m "describe the change"
git push                               # keeps GitHub as the master copy
deploy\windows\make_update.ps1 -OutDir E:\    # E: = the USB stick
```

The script refuses to run with uncommitted changes, and names the file with
date and commit, e.g. `dtect-update-20261201-1814-73286f7.tar.gz`.

## 4. Installing an update (Pi)

1. Plug the USB stick into the Pi.
2. App → Service → **Exit to terminal** → log in.
3. `dtect update` → shows the installed and new version, backs up, installs, restarts.
4. `dtect kiosk` → back to the app. Check the version with `dtect status`.

If something is wrong: `dtect rollback`. The last 5 versions are kept in
`/var/backups/dtect/`. An update that adds Python packages needs internet; without
it, the update undoes itself and the old version keeps running.

## Backing up results

```bash
sudo mount /dev/sda1 /mnt
sudo cp -r ~/DTECT/data/results /mnt/results-$(date +%F)
sudo umount /mnt
```

## Troubleshooting

| Problem | Check |
|---|---|
| App not running | `dtect status` · `journalctl -u dtect -b` |
| Kiosk screen black | `journalctl -u dtect-kiosk -b` |
| Meters "open failed" | re-plug the meters (USB rule `/etc/udev/rules.d/99-unit-dmm.rules`) |
| Controller not found | user in `dialout` (`groups`) → reboot once after setup |
| No Exit to terminal button | `sudo bash ~/DTECT/deploy/pi/setup_pi.sh` (installs `dtect` + its sudo rule) |
| Kiosk locked, no button | SD card on PC → `bootfs/cmdline.txt` → add ` systemd.unit=multi-user.target` to the end of the line → boot → `Alt+F2` → log in. `dtect kiosk-on` removes it again. |
| See USB devices | `~/DTECT/.venv/bin/python ~/DTECT/tools/scan_usb.py` |

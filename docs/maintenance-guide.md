# D-TECT maintenance manual

Use a D-TECT Administrator or Maintenance account for Service and Backups. Use the separate Raspberry Pi account at the Linux login prompt. Finish the current order or pause scanning before maintenance. Keep the test supply off when servicing leads, meters, or the relay controller. [Operator manual](user-guide.md) · [Hardware reference](hardware.md)

## Kiosk and Raspberry Pi access

- **Leave for maintenance.** Select **Service → Exit to Raspberry Pi** and confirm. D-TECT turns the test outputs off, closes the browser and backend, and returns to the Linux login prompt. Sign in as the Pi user. On installations with a desktop, that account can start it with `sudo systemctl start display-manager.service`.
- **Return to production.** Run `dtect kiosk` from the Pi terminal. It starts the backend as needed and switches the display to D-TECT. A reboot also returns to the kiosk when startup is enabled.
- **Keep the kiosk off.** Run `dtect kiosk-off` from the Pi terminal. It stops both services and disables automatic D-TECT startup. On a Pi with a desktop the next boot returns to the normal desktop target. Use `dtect kiosk-on` to restore kiosk boot.
- **Inspect.** Run `dtect status`. Use `journalctl -u dtect -b` for app logs and `journalctl -u dtect-kiosk -b` for browser and display logs.
- **Power off.** Use **System shutdown** in the bench browser when maintenance is complete. The app requests controller power-down and schedules OS shutdown. Wait for the Pi to finish shutting down before switching off external power.

If the kiosk cannot be controlled from the app, use a Pi console or an existing authorised SSH session and run `dtect terminal`. If neither is available, power down the station, then open the SD card boot partition on another computer. Add `systemd.mask=dtect-kiosk.service` to the existing single line of `cmdline.txt` and boot to the Pi console. `dtect kiosk-on` removes the temporary override for the next boot.

## Update and rollback

1. On the development PC, build and commit the frontend when it changes, push the code, then create the USB bundle from the release commit. [Bundle command](raspberry-pi-setup.md#prepare-the-pi-and-installer)
2. With the order finished, exit to Raspberry Pi, sign in as the Pi user, plug in the USB drive, and run `dtect update`. To select a particular archive, pass its path.
3. Run `dtect kiosk` and check the installed version with `dtect status`.
4. If the new version is unsuitable, exit again and run `dtect rollback`. Code rollback uses the archives in `/var/backups/dtect` and retains station data. Always make a separate data backup before an update.

When upgrading an existing kiosk to the new startup and exit workflow, run `sudo bash deploy/pi/setup_kiosk.sh` from the updated installation once. This installs the new systemd unit and refreshes the root-owned maintenance command. It starts the kiosk as its last step.

## Back up station data

A recovery file contains the SQLite station database, including design revisions, approvals, results, named accounts with password hashes, and audit history. Keep recovery files in an access-controlled location off the Pi. Copy `config/settings.json` separately to preserve meter assignments and station settings. Keep a secure record of the Windows backup destination credentials so they can be entered again on a replacement Pi.

- **Manual copy.** In **Backups**, select **Download current backup** and store the resulting `.sqlite3` file on approved off-Pi storage. **Save backup now** writes a copy to the configured destination. Confirm that the resulting file appears with the expected time.
- **Windows share.** An Administrator configures and verifies the destination under **Backups → Windows backup destination**. Run `sudo bash deploy/pi/install_backup_timer.sh` on the Pi. [Windows destination setup](production-workflow.md#daily-backup-to-a-windows-folder)
- **Mounted storage.** If no Windows destination is configured, mount a dedicated backup drive at a stable path writable by the app's Pi user. Run `sudo bash deploy/pi/install_backup_timer.sh /mnt/dtect-backups` using the actual mount path. Configure the mount to survive reboot if it will be used for automatic backups.
- **Verify automatic copies.** Check **Backups**, `systemctl list-timers dtect-backup.timer`, and `journalctl -u dtect-backup.service`. The timer checks hourly at 15 minutes past the hour and saves one successful daily copy. It works while the D-TECT app is stopped. If storage was unavailable, check for a new copy after the next retry. Periodically verify a restore on a separate training or spare station.

## Recover a station

1. On a new Pi, install D-TECT and set up **T07254** as Superadmin. Copy the chosen recovery file to a computer or drive accessible to the browser. [Fresh-Pi procedure](raspberry-pi-setup.md)
2. Finish the order and turn off the test outputs. Sign in as Superadmin, then choose **Restore** in **Backups** or upload the recovery file. Confirm the replacement. D-TECT saves a recovery copy of the current database before applying the selected backup.
3. Sign in with the station's current Superadmin password. Check the expected designs and recent results. Use **Copies saved before a restore** if you need to undo the replacement.
4. Re-enter the backup destination, confirm the timer, and recheck meter assignments, supply mode, and the calibration transformer before production. If you copy `config/settings.json` from the old Pi, stop the backend first and validate the settings against the hardware connected to the replacement Pi.

## Troubleshooting

| Symptom | Check |
|---|---|
| Kiosk stays blank or restarts | Check the backend log and verify `curl -fsS http://localhost:8000/api/health`. Then check the kiosk log. |
| Exit button is missing | Use the installed service and a local Maintenance or Admin login. Refresh the maintenance command with the kiosk installer when upgrading. |
| Arduino is missing | Check the USB cable, `dialout` membership, and whether a second app is using the serial port. |
| V1 and V2 show unexpected voltages | Verify AC voltage mode and the serial numbers in **Settings** before running a test. |
| Daily copy is missing | Check the backup timer, the last error in **Backups**, connectivity to the share or mount, and free space on both devices. |

# Install D-TECT on a Raspberry Pi

Use Raspberry Pi OS Lite (64-bit) for a dedicated station. The kiosk also supports a Pi with a desktop installed. Kiosk startup launches D-TECT and Chromium on the local screen. A D-TECT Maintenance or Administrator account can return the Pi to its Linux login prompt. [Maintenance manual](maintenance-guide.md)

## Prepare the Pi and installer

1. Use Raspberry Pi Imager to install the OS. Set the hostname, network, localisation, time zone, and an operating-system account with sudo access. Keep a keyboard available for maintenance and leave Linux console auto-login disabled. [Raspberry Pi Imager documentation](https://www.raspberrypi.com/documentation/computers/imager.html)
2. On a Windows development PC, check out the intended D-TECT commit and run the bundle command below from the repository root. The bundle includes the built frontend. The Pi can install it without a GitHub login.
3. Copy the generated archive to a USB drive. Connect the touchscreen, keyboard, Arduino Mega and the two meters. Keep the test supply off while setting up the station.

```powershell
# Run from a clean checkout of the release commit. Replace E: with your USB drive.
.\deploy\windows\make_update.ps1 -OutDir E:\
```

## Install on a fresh Pi

Log in as the Pi account that will run D-TECT. Internet access is required for packages. Use `lsblk -f` to identify the USB partition. In this example it is `/dev/sda1`. Replace the archive name with the file actually on the drive. The commands assume a fresh home directory with no existing D-TECT installation.

```bash
lsblk -f
sudo mkdir -p /mnt/dtect-install
sudo mount -o ro /dev/sda1 /mnt/dtect-install
tar -xzf /mnt/dtect-install/dtect-update-YYYYMMDD-HHMM-COMMIT.tar.gz -C ~
mv ~/dtect ~/DTECT
sudo umount /mnt/dtect-install

cd ~/DTECT
sudo bash deploy/pi/setup_pi.sh
PYTHONPATH=backend .venv/bin/python -m dtect.create_admin --superadmin
sudo bash deploy/pi/setup_kiosk.sh
```

Run the kiosk script last. It takes over the local display and may close the current desktop or console session. The D-TECT administrator password is separate from the Pi account password. On a replacement Pi, use the temporary administrator to restore station data before creating production accounts. [Restore steps](maintenance-guide.md#recover-a-station)

## Commission the station

1. Verify that the welcome screen and sign-in load, then log in as an administrator. Create named accounts under **Accounts** and use an independent reviewer for design approval. [Roles and approvals](production-workflow.md)
2. In **Settings**, verify the controller connection, V1 and V2 meter serials, supply mode, and measurement defaults. Leave the meters in AC voltage mode and check both readings in **Service → Meters**. Meter assignments are station-specific. [Bench hardware](hardware.md)
3. With the bench prepared and guarded, run the approved Calibration TF and verify voltage, phase, the result indicators, and the supply turning off at completion. If the controller needs firmware, open the sketch under `firmware/dtect_controller` in the Arduino IDE and select **Arduino Mega 2560** and its USB port. [Controller protocol and pin map](firmware-protocol.md)
4. Finish the order. As Maintenance or Admin select **Service → Exit to Raspberry Pi**. Confirm that the Linux login prompt appears. Sign in with the Pi account and run `dtect kiosk` to return. Reboot once during commissioning to verify automatic kiosk startup.
5. Set up and verify an off-Pi backup destination and a daily copy before releasing the station. [Backup procedure](maintenance-guide.md#back-up-station-data)

## Apply kiosk startup to an existing Pi

Update the checkout or install the matching USB bundle first. Finish any order and stop a manually launched backend before switching modes. From the updated checkout, run the kiosk installer as the Pi account with sudo access. It refreshes the kiosk service and maintenance command, enables kiosk startup, and switches the display.

```bash
cd ~/DTECT
sudo bash deploy/pi/setup_kiosk.sh
```

For USB updates, rollback, terminal access, manual mode, and recovery, use the [maintenance manual](maintenance-guide.md). For development with VS Code, see [Raspberry Pi development setup](raspberry-pi-dev.md).

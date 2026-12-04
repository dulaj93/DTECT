# Connect a Windows backup folder to the Raspberry Pi

The Pi uses a **Windows username and password** to open a shared backup folder. Your D-TECT operator and admin logins stay separate.

For routine setup and credential changes, sign in as a D-TECT administrator and use **Backups → Windows backup destination**. Follow the [production setup](production-workflow.md#daily-backup-to-a-windows-folder) to enable scheduled backups. The terminal steps below are available for testing a manual mount.

## 1. Share a folder on Windows

1. Create a local Windows account named `dtectbackup` and give it a password.
2. Create a folder named `D-TECT-Backups`.
3. In File Explorer, right-click the folder and choose **Show more options → Give access to → Specific people**. Add `dtectbackup` with **Read/Write** access.

If your Windows PC is named `QUALITY-PC`, the share address in Windows is `\\QUALITY-PC\D-TECT-Backups`. [Windows folder-sharing instructions](https://support.microsoft.com/en-us/windows/experience/connectivity-networking/file-sharing-over-a-network-in-windows)

## 2. Open the share from the Pi

Once both devices can reach each other on the production network, run these commands from the normal Pi user account. Replace `QUALITY-PC`, `D-TECT-Backups`, and `dtectbackup` with your actual PC name, share name, and Windows username.

```bash
sudo mkdir -p /mnt/dtect-backups
sudo mount -t cifs //QUALITY-PC/D-TECT-Backups /mnt/dtect-backups \
  -o username=dtectbackup,domain=QUALITY-PC,uid=$(id -u),gid=$(id -g),\
file_mode=0600,dir_mode=0700
```

If the PC name does not resolve, use its local IP address in `//QUALITY-PC/D-TECT-Backups` and keep the actual Windows PC name in `domain=`. [Linux SMB mount documentation](https://manpages.debian.org/bookworm/cifs-utils/mount.cifs.8.en.html)

If `sudo` asks for a password first, enter your **Pi password**. When the mount command asks for `dtectbackup`'s password, enter the **Windows password** you created in step 1.

## 3. Test the connection

```bash
mountpoint -q /mnt/dtect-backups && touch /mnt/dtect-backups/pi-test.txt
```

If `pi-test.txt` appears in the Windows folder, the Pi has write access. This is a temporary mount for testing. Daily backups need a persistent mount so the Pi can reconnect after a restart. See **Daily backup to a Windows folder** in [production-workflow.md](production-workflow.md#daily-backup-to-a-windows-folder).

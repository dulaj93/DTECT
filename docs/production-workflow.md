# D-TECT accounts and local network setup

## Set up the station superadmin

Run these commands as the same operating system user that runs D-TECT. The command prompts for a password and creates the local database before the first sign-in.

```bash
cd /home/pi/DTECT
.venv/bin/python -m pip install -r backend/requirements.txt
PYTHONPATH=backend .venv/bin/python -m dtect.create_admin --superadmin
```

For an offline Pi, prepare a wheelhouse on a connected machine with compatible Python and Raspberry Pi architecture. Copy it into `/home/pi/DTECT/wheelhouse`. Use `--no-index --find-links wheelhouse` for the manual installation. The Pi update command also uses that wheelhouse when it installs changed requirements.

For a standalone Windows development copy, start it once to install its dependencies. Then run these commands from the project directory in PowerShell:

```powershell
$env:PYTHONPATH = "backend"
.venv\Scripts\python.exe -m dtect.create_admin --superadmin
```

The command provisions **T07254** with a temporary password. Use the same command from the station terminal to reset that password. On upgrade, an existing T07254 account keeps its password and receives the Superadmin role. New stations can start with this single account and add regular administrators from **Accounts**.

Start D-TECT and sign in as **T07254** to choose a new password. The sign-in form also accepts `t07254` and `T7254` with the same password. Reloading a D-TECT tab signs out the browser session. A session also expires after 15 minutes of inactivity.

Superadmin can permanently delete accounts, designs and their revisions, test results, audit entries, and saved backups. Regular administrators can disable designs and other accounts. Supervisors can disable designs and manage operator accounts. Disabling a design blocks new tests and keeps its revisions and results. Use separate Engineer and Quality accounts for design approval.

Use a separate storage directory for simulator training so training approvals and attempts stay outside the production database. For example, create a training directory, copy the bundled recipes into it, and set these variables before creating its administrator or starting Uvicorn:

```bash
mkdir -p /home/pi/DTECT/data/training
cp -a /home/pi/DTECT/recipes /home/pi/DTECT/data/training/
export DTECT_HOME=/home/pi/DTECT/data/training
export DTECT_SIMULATE=1
```

Use a separate terminal for production so it uses the default data directory.

## Allow access from Windows PCs

For plain HTTP on a trusted local subnet, start D-TECT with the Pi's actual private subnet in `DTECT_HTTP_LAN_SUBNET`.

```bash
cd /home/pi/DTECT
DTECT_HTTP_LAN_SUBNET=10.250.232.0/24 .venv/bin/python -m uvicorn dtect.main:app \
  --app-dir backend --host 0.0.0.0 --port 8000 --forwarded-allow-ips 127.0.0.1
```

Other PCs on that subnet can open `http://<Pi-IP>:8000`. Bench controls remain available at `http://localhost:8000` on the Pi. HTTP sends sign-in data without encryption.

### HTTPS access

Set a stable LAN IP or DHCP reservation for the Pi and give it a name in local DNS. Configure your organization's HTTPS reverse proxy on the Pi. Here is a Caddy example for the site name `dtect.factory.test`.

```caddyfile
dtect.factory.test {
    tls internal
    reverse_proxy 127.0.0.1:8000 {
        header_up X-Forwarded-For {remote_host}
    }
}
```

Install your internal CA root as a trusted certificate on the office PCs. For domain-joined Windows PCs, IT can distribute it by Group Policy. These PCs then use `https://dtect.factory.test` in Edge or Chrome. If your organization already has a certificate authority, configure its server certificate and key in place of `tls internal`.

Bind Uvicorn to loopback on port 8000 and trust forwarded headers only from the local reverse proxy. For the manually started app, the default bind address is already loopback. For the installed systemd backend, update its `ExecStart` binding from `0.0.0.0` to `127.0.0.1` using a systemd override. Keep the proxy forwarding the actual client address. D-TECT uses that address to allow run starts, STOP, and hardware controls from the bench browser. The bench can continue to use `http://localhost:8000`.

## Backups and recovery

The **Backups** screen is available to Maintenance, Admin, and Superadmin. **Download current backup** saves one recovery file to the browser's computer. **Save backup now** writes a copy to the configured backup storage. Once T07254 is provisioned, Superadmin restores recovery copies and keeps the station's current Superadmin password across restores.

A recovery file includes transformer design revisions and approvals, test results, named accounts with their password hashes, and audit history. Historical JSON results are imported once so they are included. Keep access to the backup folder restricted. Bench-specific settings in `config/settings.json` can be copied separately if you need to preserve meter assignments or calibrations.

### Daily backup to a Windows folder

1. On an always-on Windows PC, share a dedicated folder such as `D-TECT-Backups`. Give a dedicated Windows account permission to read, write, rename, and delete files through both the share and the folder's security settings. Use a stable hostname or IP that the Pi can reach. [Windows file sharing](https://support.microsoft.com/en-us/windows/experience/connectivity-networking/file-sharing-over-a-network-in-windows)
2. Sign in to D-TECT as an administrator and open **Backups → Windows backup destination**. Enter the Windows hostname or IPv4 address, share name, domain, username, and Windows password. For a local Windows account, use the Windows computer name in the domain field.
3. Select **Verify and save destination**. D-TECT verifies the account can write to the `D-TECT` subfolder before using the new connection. To change the host or rotate the account or password, return to this form and verify the updated values. Use **Save backup now** to make an immediate copy.
4. If the Pi does not already have the daily backup timer, install it once after saving the destination.

   ```bash
   cd /home/pi/DTECT
   sudo bash deploy/pi/install_backup_timer.sh
   ```

   The installer makes an initial copy, then the timer checks hourly at 15 minutes past the hour and keeps one successful automatic copy per Pi calendar day. It uses the saved destination even while the app is stopped. If the PC is asleep or the share is disconnected, the next check retries. See **Backups** for status or use `journalctl -u dtect-backup.service` on the Pi.

The updated Python requirements include the SMB client. When updating an offline Pi, include its wheels and dependencies in the existing update wheelhouse.

For a dedicated USB drive, mount it at a stable path and pass that path to the timer installer. Stations with an app-configured Windows destination use it in preference to mounted storage.

### Recover after replacing a Pi

1. Install D-TECT on the replacement Pi and create a temporary administrator using the setup above.
2. Sign in and open **Backups**. Select **Restore** next to a saved backup, or upload a recovery file. On Windows, browse to the shared folder to find the file.
3. Confirm the restore after stopping or finishing the current test. D-TECT validates the file, saves a copy of the current database, and replaces the designs, results and users in one transaction.
4. Sign in with an account and password that existed in the chosen backup. If you chose the wrong dated file, use **Copies saved before a restore** to undo that restore.
5. Reconnect the Windows share and install the daily timer on the replacement Pi.

Bundled recipes are imported as drafts the first time the database is created. The real-bench workflow asks the operator to confirm the setup once per order before its barcode can start a test.

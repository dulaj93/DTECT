# D-TECT on Raspberry Pi — setup via GitHub

The code goes **Windows PC → GitHub (private repo) → Raspberry Pi**.
The Pi never needs Node.js: the built web app in `backend/dtect/web/` is committed.

What is **not** in Git (stays on each machine): `config/settings.json`, `data/` (results),
`.venv/`, `frontend/node_modules/`.

---

## 1. Windows — upload to GitHub (once)

Run in `03_Build\DTECT`:

```powershell
git add -A
git commit -m "D-TECT: Pi deployment"
gh repo create DTECT --private --source . --remote origin --push
```

Keep the repo **private** — `config/settings.example.json` holds the meter serials and the
default service PIN.

## 2. Raspberry Pi — prepare the SD card

1. Flash **Raspberry Pi OS Lite (64-bit)** with Raspberry Pi Imager.
   Lite (no desktop) is best: the kiosk takes over the screen itself.
2. In Imager's *OS customisation* set: hostname (e.g. `dtect-1`), username/password,
   Wi-Fi (or use Ethernet), locale/timezone, and **enable SSH**.
3. Boot the Pi, then from the PC: `ssh <user>@dtect-1.local`

## 3. Raspberry Pi — download the project

```bash
sudo apt update && sudo apt install -y git gh
gh auth login          # GitHub.com → HTTPS → "Login with a web browser" → enter the code on your PC
git clone https://github.com/<your-account>/DTECT.git ~/DTECT
cd ~/DTECT
```

(`gh auth login` lets the Pi read the private repo. Alternative: a read-only fine-grained
access token used as the password when cloning.)

## 4. Raspberry Pi — install

```bash
sudo bash deploy/pi/setup_pi.sh      # packages, USB rules, Python venv, dtect.service (port 8000)
```

Check it: open `http://dtect-1.local:8000` from the PC. Then the touchscreen kiosk:

```bash
sudo bash deploy/pi/setup_kiosk.sh   # boot straight into the fullscreen app
sudo reboot
```

## 5. First start on the bench

1. Plug in the Arduino Mega controller and both UT61B+ meters
   (re-plug the meters once after setup so the USB rule applies).
2. In the app: **Settings** (PIN `1234`) → check the V1/V2 meter serials, relay port
   (empty = auto-detect), supply mode → **change the PIN**.
3. Run a known-good unit before production use.

The Arduino firmware (`firmware/dtect_controller`) is flashed from the Windows PC with the
Arduino IDE, not from the Pi.

---

## Updating (every change)

**Windows** — if you changed anything in `frontend/`, rebuild first:

```powershell
cd frontend; npm run build; cd ..
git add -A
git commit -m "describe the change"
git push
```

**Pi** (over SSH):

```bash
cd ~/DTECT
git pull
.venv/bin/pip install -r backend/requirements.txt -q   # only needed if requirements changed
sudo systemctl restart dtect
sudo systemctl restart dtect-kiosk                      # reloads the screen
```

> Recipes live in `recipes/` and are in Git. If recipes are edited **on the Pi**, commit and
> push them from the Pi (`git add recipes && git commit -m "recipes" && git push`) before
> the next `git pull`, otherwise the pull will refuse to overwrite them.

## Backing up results

Results are only on the Pi (`~/DTECT/data/results/`). Copy them to the PC:

```powershell
scp -r <user>@dtect-1.local:~/DTECT/data/results .\pi-results
```

## Troubleshooting

| Problem | Check |
|---|---|
| App not reachable | `sudo systemctl status dtect` · `journalctl -u dtect -f` |
| Meters "open failed" | `/etc/udev/rules.d/99-unit-dmm.rules` exists → re-plug the meters |
| Controller not found | user is in `dialout` (`groups`) → reboot once after setup |
| Black screen / no kiosk | `journalctl -u dtect-kiosk -f` · `Ctrl+Alt+F2` for a console |
| See USB devices | `.venv/bin/python tools/scan_usb.py` |

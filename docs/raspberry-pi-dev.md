# D-TECT on Raspberry Pi — development with VS Code

Use the Pi as a normal desktop computer: edit the code in VS Code on the Pi, run it on
the real bench, and sync through GitHub. No kiosk.

```
PC  ⇄  GitHub (private repo dulaj93/DTECT)  ⇄  Pi (VS Code)
        git push / git pull on both sides
```

Needs **Raspberry Pi OS (64-bit) with desktop** (not Lite).

---

## 1. One-time setup on the Pi

Open a terminal on the Pi and run:

```bash
cd ~/DTECT
git checkout -- deploy/pi/             # drop the leftover file-permission change from the kiosk setup
git remote -v                          # no "origin"? →  git remote add origin https://github.com/dulaj93/DTECT.git
gh auth status || gh auth login        # GitHub sign-in on the Pi (needed for pull and push)
git pull
sudo bash deploy/pi/setup_pi.sh        # Python environment, USB rules, background service
sudo bash deploy/pi/setup_dev.sh       # kiosk OFF, VS Code, Node.js, frontend packages
git config --global user.name  "Your Name"
git config --global user.email "you@example.com"
sudo reboot
```

After the reboot the Pi starts to its desktop. The app still runs in the background:
open **http://localhost:8000** in Chromium.

## 2. Daily work

```bash
cd ~/DTECT && git pull                 # get changes made on the PC
code ~/DTECT                           # open VS Code
```

In VS Code:

| What | How |
|---|---|
| Run/debug on the **real bench** | Run and Debug → **D-TECT: bench (real hardware)** → F5 |
| Run without hardware | **D-TECT: simulator (no hardware)** → F5 |
| Open the app | http://localhost:8000 |
| Change the UI with live reload | Terminal → Run Task → **D-TECT: frontend dev server** → http://localhost:5173 (keep F5 running too) |
| Make UI changes permanent | Run Task → **D-TECT: build frontend into the app** (writes `backend/dtect/web/`) |
| Tests | Testing panel, or Run Task → **D-TECT: run tests** |
| Back to the background app | stop debugging, then Run Task → **D-TECT: start background service** |

F5 first stops the background service: only one program can use the relay controller
and the meters at a time. Python changes need a restart (Ctrl+Shift+F5).

Save to GitHub (VS Code Source Control panel, or):

```bash
git add -A && git commit -m "what changed" && git push
```

On the PC, `git pull` before you edit there, so both sides stay in step.

## 3. Good to know

- `config/settings.json` and `data/` (results) are **not** in Git: each machine keeps its own.
- Bundled recipes in `recipes/` are imported as drafts when the database is created. Edits and approvals in the app live in the local SQLite database. See [account and database setup](production-workflow.md).
- After `git pull` on the Pi, the background app keeps running the old code until
  `sudo systemctl restart dtect` (or a reboot).
- The Pi now holds your GitHub sign-in. Before the bench goes into production, remove it
  (`gh auth logout`) and switch to the USB update method in
  [raspberry-pi-setup.md](raspberry-pi-setup.md).

## Troubleshooting

| Problem | Check |
|---|---|
| F5: "address already in use" | Run Task → **D-TECT: stop background service** |
| Meters/controller not found | another D-TECT is running (background service or a second F5) |
| `code` not found | `sudo apt install code` (Raspberry Pi OS with desktop) |
| Frontend build fails | `cd frontend && npm ci` |
| Background app logs | `journalctl -u dtect -f` |

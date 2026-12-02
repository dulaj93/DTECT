# D-TECT — Dulaj's Transformer Evaluation & Check Tool

No-load test application for assembled transformers. It switches the transformer's
leads to a voltmeter through the bench relay card, applies the input voltage,
measures every winding and tap, and gives a clear **PASS / FAIL** per unit.

Runs as a local web app: the same code on a **Windows PC** (development, first use)
and on a **Raspberry Pi** with a 10" touchscreen in kiosk mode (production).

| | |
|---|---|
| Backend | Python 3.11+ · FastAPI · pyserial (relay controller) · hidapi (UT61B+ meters) |
| Frontend | React 18 · TypeScript · Vite · Tailwind (built into `backend/dtect/web/`, so the Pi needs no Node.js) |
| Controller | Arduino Mega 2560, firmware `firmware/dtect_controller` |
| Storage | JSON files — recipes in `recipes/`, results in `data/results/` (no database) |

---

## Start it

### Windows

Double-click **`deploy/windows/start.bat`** (first run creates `.venv` and installs
packages), or from PowerShell:

```powershell
deploy\windows\start.ps1             # real bench
deploy\windows\start.ps1 -Simulate   # no hardware — simulator
```

The browser opens at http://localhost:8000.

### Raspberry Pi (development, VS Code)

Edit and run on the Pi itself, syncing through GitHub — see
[docs/raspberry-pi-dev.md](docs/raspberry-pi-dev.md).

```bash
cd ~/DTECT && git pull
sudo bash deploy/pi/setup_pi.sh      # Python environment, USB rules, background service
sudo bash deploy/pi/setup_dev.sh     # kiosk off, VS Code, Node.js, frontend packages
code ~/DTECT                         # F5: run on the bench or the simulator
```

### Raspberry Pi (production kiosk — optional)

The production Pi holds no GitHub credentials: versions travel on a USB stick.

```powershell
deploy\windows\make_update.ps1 -OutDir E:\   # PC: update file from the last commit → USB stick
```

```bash
# Pi, first install (files unpacked from the update file to ~/DTECT)
sudo bash deploy/pi/setup_pi.sh      # packages, USB permissions, venv, dtect.service, dtect command
sudo bash deploy/pi/setup_kiosk.sh   # boots straight into the fullscreen app
# Pi, later: app → Service → Exit to terminal → log in →
dtect update                         # from the USB stick (backup + rollback: dtect rollback)
dtect kiosk                          # back to the app
```

Other PCs on the network can open `http://<pi-address>:8000` (handy for editing recipes).
Full step-by-step (first install, updates, maintenance, backups): [docs/raspberry-pi-setup.md](docs/raspberry-pi-setup.md).

---

## The screens

| Screen | For | What it does |
|---|---|---|
| **Run** | Operator | Pick the transformer → enter serial → safety confirm → live steps with V1/V2 and diagram → big PASS/FAIL → next unit |
| **Transformers** | Engineer | Create/edit recipes: details → windings & taps → relays & wire colours (auto-assign) → test steps (auto-generated) → review |
| **Results** | Everyone | Units per day, step details, CSV download, print |
| **Service** 🔒 | Technician | Manual relay routes, input supply, live meters, controller console |
| **Settings** 🔒 | Technician | Ports, meter serials (V1/V2), supply mode, timings, simulator, PIN |

🔒 = service PIN (default `1234`, change it in Settings). The red **STOP** button in the
top bar is always available: it opens every relay and drops the supply.

---

## How a test works

1. The recipe says which winding is energized and at which input level (115/230/300/400/500/600 V).
2. The input is switched (automatic) or set by the operator (manual), then **V1 must read within ±10 %** of that level.
3. For each step the controller closes one route (A: start relay 1–16 + end/tap relay 17–32, or B: primary tap 37–40) — the firmware adds the gate relays and never allows more than one route.
4. After the settle time the app waits until *N* consecutive V2 readings agree within 1 %
   (Settings › Measurement; a step that never settles fails as "not stable"), averages them and compares with
   `expected = nominal × V1 / excitation_nominal`,
   passing when `|measured − expected| ≤ max(expected × tol %, min Δ V)`.
5. Full windings also get the phase check (controller pin 3), averaged over 5 × 100 ms of samples.
   Primary-loop taps don't: they share the energized winding's start, so their polarity is fixed.
6. **Every result is confirmed.** A step passes only after **2** passing checks and fails only
   after **3** failing checks; each re-check opens and re-closes the route and takes fresh meter
   and phase readings. Mixed results (e.g. fail, pass, pass) are flagged "inconsistent". The V1
   input check uses the same 2 / 3 rule. (Settings › Measurement can raise, not lower, these.)
7. Relays open, supply drops, the result is saved to `data/results/<date>/`.

Details: [docs/user-guide.md](docs/user-guide.md) · [docs/hardware.md](docs/hardware.md) ·
[docs/firmware-protocol.md](docs/firmware-protocol.md)

---

## Folder layout

```
backend/dtect/        Python package
  domain/           recipe model, routing, ratio rules, step generation + validation
  engine/runner.py  test state machine
  hardware/         relay controller, meters (UT61B+), simulator, bench facade
  storage/          recipe + result files
  api/              REST endpoints + /ws live data
  web/              built frontend (generated — do not edit)
backend/tests/      pytest suite (runs on the simulator)
frontend/           React source
firmware/           Arduino Mega sketch
config/             settings.example.json (settings.json is local, not in git)
recipes/            transformer recipes (*.json)
data/results/       test results (local, not in git)
deploy/             Windows launcher, Raspberry Pi setup + kiosk
tools/              bench tools: meters, USB scan, relay click test
docs/               hardware, protocol, user guide, relay test map (xlsx)
```

## Development

```powershell
python -m venv .venv; .venv\Scripts\pip install -r backend\requirements.txt
.venv\Scripts\python -m pytest backend                 # 37 tests, simulator only
.venv\Scripts\python -m uvicorn dtect.main:app --app-dir backend --reload --port 8000

cd frontend; npm install
npm run dev        # UI on :5173 with hot reload, proxies the API to :8000
npm run build      # REQUIRED before committing UI changes → backend/dtect/web/
```

The previous version (v4) is archived unchanged in `../_archive/AA_atb_v4_2026-10-21/`.

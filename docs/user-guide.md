# D-TECT — User guide

## Operator: testing units

1. **Run** screen → tap the transformer card (search by name or ID).
   A red *Needs fixing* badge means the recipe is incomplete — ask the engineer.
2. Enter your name once (remembered) and **scan or type the serial number** → *Start test*.
3. Check the three points in the confirmation box:
   - the transformer is connected with the right lead colours,
   - the safety cover is closed,
   - the input voltage is **set to the level shown** (manual mode) or will switch automatically.
   Then *Power on & test*.
4. Watch the steps fill in. The diagram highlights the winding being measured.
5. Result:
   - **PASS** (green) — scan the next serial and press *Next* (or Enter).
   - **FAIL** (red) — the failed steps are marked; *Retest* the same unit or move on.
   - **STOPPED / NOT TESTED** — the reason is shown (e.g. "Input voltage is 205 V but this test needs 230 V").
6. *Finish* when the batch is done.

**STOP** (top right, red) works on every screen: all relays open and the supply drops at once.

## Engineer: creating a transformer

**Transformers → New transformer**, then work through the tabs (the diagram on the right
updates as you type; the status chip shows how many problems remain):

1. **Details** — name (the ID is created from it), type, VA, and the **input voltage** the
   energized winding gets. Default tolerance (%) and minimum window (V) for new steps.
2. **Windings** — add primary/secondary windings with their voltages, add taps with their
   voltage from the winding start, and press **Energize this** on the winding that gets the
   supply (normally P1). If the supply goes on a tap, select *supply on this tap*.
   The energized winding can have at most 4 measured taps (relays 37–40).
3. **Relays** — press **Auto-assign relays**. Every lead gets its relay = wire number
   (start 1–16, end/tap 17–32, energized taps 37–40; the energized mains leads are EN+/EN−).
   Change any number if the harness differs, and pick each lead's wire colour.
4. **Test steps** — generated automatically. Untick steps you do not want, adjust
   tolerance per step. Re-generating keeps these changes.
5. **Review** — fix every red item, then **Save**.

### Tolerances

A step passes when `|measured − expected| ≤ max(expected × tolerance %, min Δ V)`.
The **min Δ** is a floor for small voltages: at 5 % a 1 V winding would get only ±0.05 V,
which meter noise alone can exceed; with min Δ = 0.1 V it gets ±0.1 V. Large windings are
unaffected (230 V at 5 % = ±11.5 V).

## Technician

- **Service** (PIN): close any single route by hand (A: one start + one end relay, or B),
  read the phase input, switch/record the supply level, see both meters live, and watch the
  controller traffic in *Console*.
- **Settings** (PIN): controller port (or auto-detect), V1/V2 meter serials, supply mode
  (manual/automatic), V1 tolerance, settle time, averaging, phase check, simulator, PIN.
- **Simulator**: Settings › Simulator ON (or `start.bat simulate`) runs everything without
  hardware — results are marked *Simulator run*.

### Bench tools (stop the app first; one program per port)

```
.venv\Scripts\python tools\read_dual_continuous.py --v1 201975524A08 --v2 201929524E08
.venv\Scripts\python tools\relay_click_test.py COM5
.venv\Scripts\python tools\scan_usb.py
```

### Where things are stored

| What | Where | Backup? |
|---|---|---|
| Recipes | `recipes/<id>.json` | in git |
| Results | `data/results/<date>/` (one JSON per unit + `summary.csv`) | copy the folder |
| Settings | `config/settings.json` | local per bench |

# D-TECT — User guide

## Operator: testing units

1. Tap anywhere on the D-TECT welcome screen, then sign in with your operator ID and password on the bench. Tap either field to open the touch keyboard.
2. Open **Run** and select an approved design. Use its schematic to connect the DUT to the test leads.
3. Enter the order reference and choose **Start order**. Results opens with all recorded attempts for that exact reference across test dates.
4. On the real bench, check the leads, close the safety cover, and make sure nobody is touching the unit. In manual supply mode, check the voltage selector against the value shown. Select **Confirm setup** before the first unit in the order.
5. Scan the serial number in the focused field. A scanner in USB keyboard mode with an Enter suffix starts the test. For manual entry, use **Keypad** or type the serial and select **Start test**.
6. After a saved PASS or FAIL, the scanner field is ready for the next unit in the same order. Check the leads and close the safety cover before scanning each unit. Use **Retest** to repeat a serial or **Finish order** to return to design selection. Confirm setup again after STOP, a test error, or **Pause scanning**. Open **Order results** to review prior attempts.

The red **STOP** button at the bench requests relay and supply shutdown. If the station reports that shutdown commands were unconfirmed, check the bench locally before continuing.

On the Raspberry Pi bench, **System shutdown** is available on the sign-in screen and from every account. Finish the test and pause scanning before shutting down. Wait for the Pi to shut down before switching off external power.

Use **Zoom in** on a schematic to enlarge the leads and numbers, then scroll to the winding you need. Select **Fit** to see the full diagram again. A `*` beside a wire colour name, such as `Yellow*`, marks the winding start when it shares its colour with another lead on that winding.

Tap a text field to open the on-screen keyboard. The unit serial field stays ready for the scanner, with **Keypad** available for manual entry.

Every signed-in role can browse **Results** by date or order reference, open individual measurements, and download CSV files.

## Supervisor or Engineer: creating a transformer

**Designs → New design**, then work through the tabs (the diagram on the right
updates as you type; the status chip shows how many problems remain):

1. **Details** — name (the ID is created from it), type, VA, and the **input voltage** the
   energized winding gets. Default tolerance (%) and minimum window (V) for new steps.
2. **Windings** — add primary/secondary windings with their voltages, add taps with their
   voltage from the winding start, and press **Energize this** on the winding that gets the
   supply (normally P1). If the supply goes on a tap, select *supply on this tap*.
   The energized winding can have at most 4 measured taps (relays 37–40).
3. **Relays** — press **Auto-assign relays**. Every lead gets its relay = wire number
   (start 1–16, end/tap 17–32, energized taps 37–40). The energized mains leads are labelled **L** and **N**.
   Change any number if the harness differs, and pick each lead's wire colour.
4. **Test steps** — generated automatically. Untick steps you do not want, adjust
   tolerance per step. Re-generating keeps these changes.
5. **Review** — fix every red item, **Save**, and select **Submit to Quality**.

### Tolerances

A step passes when `|measured − expected| ≤ max(expected × tolerance %, min Δ V)`.
The **min Δ** is a floor for small voltages: at 5 % a 1 V winding would get only ±0.05 V,
which meter noise alone can exceed; with min Δ = 0.1 V it gets ±0.1 V. Large windings are
unaffected (230 V at 5 % = ±11.5 V).

## Quality

Open an in-review revision from **Designs**. Use its tabs to inspect the saved parameters and generated test steps. Select **Approve revision** to release it for production, or **Return to author** with a reason. Approval requires a different account than the author. The **Results** screen identifies the revision and operator for every saved attempt.

## Maintenance and administration

- **Service** has manual relay and supply controls, phase readings, live meters, and the controller console.
- On the Pi, Maintenance and Admin can choose **Service → Exit to Raspberry Pi** after finishing the order. Sign in at the Linux prompt with the Pi account. [Kiosk and maintenance manual](maintenance-guide.md)
- **Settings** has meter assignments, the supply mode, measurement timings and thresholds, and the simulator setting. **Save settings** applies the changes to all accounts on the station and preserves them across restarts.
- To reload the Calibration TF timing profile, select **Restore measurement defaults** under **Measurement**, then **Save settings**.
- **Accounts** lets administrators disable other accounts. Supervisors can create, disable, and reset passwords for operator accounts. Admins and supervisors can disable designs from **Designs**.
- **Superadmin** is the T07254 account. It has the Admin permissions and can permanently delete accounts, designs, saved results, audit entries, and backup copies.
- Sign in with the temporary password supplied when an account is created or reset, then choose a new password of at least four characters. Use **Change password** in the app header to update it later.
- **Audit** shows approvals, account activity, and maintenance actions.
- **Backups** lets Maintenance and Admin check their daily copies, download a backup, or restore designs, results, and users. See [backup and recovery setup](production-workflow.md#backups-and-recovery).

### Bench tools on Windows

Stop D-TECT before running these tools so they can open the bench ports.

```
.venv\Scripts\python tools\read_dual_continuous.py --v1 201975524A08 --v2 201929524E08
.venv\Scripts\python tools\relay_click_test.py COM5
.venv\Scripts\python tools\scan_usb.py
```

See [local network and account setup](production-workflow.md) for first-time setup and backups.

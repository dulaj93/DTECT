# D-TECT relay controller: firmware protocol

Firmware: `firmware/dtect_controller/dtect_controller.ino` (Arduino Mega 2560)
Identifier: `DTECT-CTRL v5`

## Link

| Setting | Value |
|---|---|
| Baud | 115200, 8N1 |
| Line ending | `\n` or `\r\n` (a bare `\r` also ends a line) |
| Case | Commands are case-insensitive (`route a 3 20` = `ROUTE A 3 20`) |
| Separators | One or more spaces (or tabs) between words |
| Max line length | 48 characters; longer lines get `ERR LINE_TOO_LONG` and are ignored |
| Replies | Exactly one line per command, starting with `OK` or `ERR <reason>` |
| Blank lines | Ignored, no reply |

Opening the serial port resets the Mega (DTR auto-reset). The host must wait for
`OK READY DTECT-CTRL v5` (about 1–2 s after opening) before sending commands.

## Unsolicited lines

These are the only lines the firmware sends without being asked:

| Line | When |
|---|---|
| `OK READY DTECT-CTRL v5` | After boot/reset. All outputs are OFF. |
| `ERR WATCHDOG` | The watchdog turned measurement relays, supply and indicators OFF. |

The host should clear its recorded measurement route and supply state on either message.

## Commands

| Command | Success reply | Effect |
|---|---|---|
| `PING` | `OK DTECT-CTRL v5` | Nothing. Feeds the watchdog (heartbeat). |
| `ROUTE A <a1> <a2>` | `OK ROUTE A <a1> <a2>` | Opens all 40 relays, waits 50 ms, then closes a1, a2, RL33, RL34 one at a time, 20 ms apart. `a1` = 1–16, `a2` = 17–32. |
| `ROUTE B <b>` | `OK ROUTE B <b>` | Opens all 40 relays, waits 50 ms, then closes b, RL35, RL36 one at a time, 20 ms apart. `b` = 37–40. |
| `STARTUP` | `OK STARTUP` | Energizes A14 and relay 16 on A15 when the measurement and supply outputs are off. D-TECT sends this after identifying the controller. |
| `POWERDOWN` | `OK POWERDOWN` | Clears the test outputs and indicators, then drives A14 HIGH. D-TECT requires this acknowledgement before requesting system shutdown. |
| `OPEN` | `OK OPEN` | All 40 measurement relays OFF. **Does not change the supply** (use `SUPPLY OFF`). |
| `SUPPLY <level>` | `OK SUPPLY <level>` | All supply channels OFF, waits 100 ms, then turns on the single channel for `<level>` (no change if that level is already on). Levels: 115, 230, 300, 400, 500, 600. |
| `SUPPLY OFF` | `OK SUPPLY OFF` | Supply relays and the Energized indicator turn off. |
| `RESULT <NONE\|PASS\|FAIL>` | `OK RESULT <NONE\|PASS\|FAIL>` | Clears or sets the result indicators. Displaying a verdict requires the test outputs to be off. |
| `PHASE` | `OK PHASE <0\|1> <pct>` | Samples the phase-test input (pin 3) every 0.5 ms for 100 ms (200 samples = 5 cycles at 50 Hz). `<pct>` = share of HIGH samples (0–100); the flag is 1 when `pct ≥ 50`. Takes about 100 ms. See [Phase detection](#phase-detection). |
| `STATUS` | `OK STATUS route=<r> supply=<s> phase=<p> wd=<ms> result=<v> system_relay=<state> a14=<level>` | Reports state, changes nothing. |

`STATUS` fields:

- `route=NONE`, `route=A <a1> <a2>` (e.g. `route=A 3 20`) or `route=B <b>` (e.g. `route=B 38`).
  The `A`/`B` route value contains spaces, so parse it up to ` supply=`.
- `supply=OFF` or `supply=<level>` (e.g. `supply=230`).
- `phase=0` or `phase=1`.
- `wd=<ms>`: milliseconds since the last valid command, measured *before* this
  `STATUS` resets the timer.
- `result=NONE`, `result=PASS`, or `result=FAIL`.
- `system_relay=ON` or `system_relay=OFF` reports the relay command based on the
  level read on A14. `a14=LOW` means on, and `a14=HIGH` means off.

Example: `OK STATUS route=A 3 20 supply=OFF phase=1 wd=842 result=NONE system_relay=ON a14=LOW`

A ROUTE command blocks for about 130 ms (A) or 90 ms (B) while relays switch;
the reply is sent after the last relay has closed.

### Error replies

An invalid command changes **nothing**: all arguments are checked before any
output is touched.

| Reply | Cause |
|---|---|
| `ERR UNKNOWN_CMD` | First word is not a known command |
| `ERR BAD_ARGS` | Wrong number of arguments (missing or extra words) |
| `ERR BAD_ROUTE` | `ROUTE` followed by something other than `A` or `B` |
| `ERR A1_RANGE 1-16` | `a1` not a whole number 1–16 |
| `ERR A2_RANGE 17-32` | `a2` not a whole number 17–32 |
| `ERR B_RANGE 37-40` | `b` not a whole number 37–40 |
| `ERR SUPPLY_NOT_CONFIGURED` | Any `SUPPLY ...` while `SUPPLY_ENABLED` is false |
| `ERR BAD_LEVEL` | Level not in the supply table |
| `ERR BAD_RESULT` | Result other than NONE, PASS or FAIL |
| `ERR OUTPUTS_ACTIVE` | STARTUP, PASS or FAIL requested while a route or supply output is on |
| `ERR LINE_TOO_LONG` | Line longer than 48 characters |
| `ERR WATCHDOG` | Unsolicited, see below |

## Relay roles

| Relays | Role | Pins |
|---|---|---|
| RL1–16 | A1: secondary winding START (voltmeter +) | A0–A7, 12, 11, 10, 9, 8, 7, 6, 5 |
| RL17–32 | A2: secondary END/tap (voltmeter −) | 14–21, 23, 25, 27, 29, 31, 33, 35, 37 |
| RL33, RL34 | Gates for A routes (secondary voltmeter + phase) | 39, 41 |
| RL35, RL36 | Gates for B routes (primary voltmeter + phase) | 43, 45 |
| RL37–40 | B: primary/energizing winding taps | 47, 49, 51, 53 |
| — | Phase-test input `PH_Test` | 3 |

Measurement relays: pin HIGH = relay ON.

## Safety rules (enforced in firmware)

1. **One route at a time.** At most 4 measurement relays are ever on
   (ROUTE A: a1 + a2 + RL33 + RL34; ROUTE B: b + RL35 + RL36). There is no
   command to switch an arbitrary relay. This replaces the old "ON ALL" test that
   froze the Mega and its USB link.
2. **Break-before-make.** Every ROUTE opens all 40 relays and waits 50 ms before
   closing the new route; relays are then closed one at a time, 20 ms apart, to
   limit inrush on the 5 V rail.
3. **A and B never together.** Starting either route opens the other.
4. **One supply relay at a time**, also break-before-make (all off, 100 ms, one on).
   The Energized indicator follows the selected supply relay, including the off interval between taps.
5. **Boot.** In `setup()` all pins are latched to their OFF levels before they become
   outputs. The Arduino prints `OK READY DTECT-CTRL v5` and waits for D-TECT to send
   `STARTUP` to turn on A14 and A15.
6. **Watchdog**, see next section.

Not enforced by firmware (host's job): the order of SUPPLY vs ROUTE. The host
should normally select the route first and then switch the supply on, and switch
the supply off before changing route, to avoid hot-switching the measurement relays.

## Watchdog

- Any **valid** command (any command that replies `OK ...`) resets the timer.
  `ERR` replies do not.
- If **3000 ms** pass without a valid command **while a measurement relay, supply relay or result
  indicator is on**, the firmware turns measurement relays, supply and indicators off and
  prints `ERR WATCHDOG` once.
- When those outputs are already off, the watchdog does nothing. The A15 startup
  relay stays on independently of the heartbeat.
- The Python backend sends `PING` about every 1 s, which keeps a route alive.
  After a watchdog shutdown, all subsequent output changes require fresh commands.

This is a software timeout in `loop()`. It protects against the host or USB link
dying, not against the Mega itself hanging.

## Phase detection

The phase detector's output can dip LOW for part of each AC cycle (near the zero
crossings) even when the windings are in phase, so a single `digitalRead` gave
random OUT results. Instead:

1. **Firmware** — each `PHASE` samples pin 3 over 100 ms (whole mains cycles) and
   reports the percentage of HIGH samples.
2. **App** — after the route settles, sends `PHASE` while collecting the V1 and
   V2 readings on that route. It takes *Settings › Phase readings averaged* windows (default 5,
   i.e. 1000 samples over 0.5 s), averages the percentages and calls the step
   **IN** phase when the average ≥ *In-phase threshold* (default 50 %).

The average is saved with every step (`phase_percent`) and shown next to IN/OUT on
the Run and Results screens, and Service › Read phase shows each reading. Use these
numbers to tune the threshold for the real detector: e.g. if in-phase units read
≈ 70–95 % and reversed ones ≈ 0–10 %, a threshold of 40–50 % has a wide margin.

`STATUS` still reports the instantaneous pin state (`phase=0|1`), for quick checks only.

## Supply table

The 16-channel card is active-LOW. These Arduino Mega pins control the supply and indicators.

| Function | Mega pin |
|---|---|
| 115 V | D38 |
| 230 V | D40 |
| 300 V | D42 |
| 400 V | D44 |
| 500 V | D46 |
| 600 V | D48 |
| Energized | A10 |
| Pass | A8 |
| Fail | A9 |
| Startup relay (channel 16) | A15 |

D-TECT sends `STARTUP` during its initial controller connection, on reconnect,
and when it sees the controller boot banner during a running session.
The Arduino drives the active-low A14 and A15 relay pins LOW, then replies
`OK STARTUP`. A backend stop leaves A14 on. An Arduino reset
can briefly clear A14 until the app sends `STARTUP` again.
The app's **System shutdown** sends `POWERDOWN` to drive A14 HIGH and leave A15 on.
Channel 16 remains
energized during normal operation and through `OPEN`,
`SUPPLY OFF` and watchdog trips. Measurement relay RL16 on D5 follows the
measurement route as before.

The Energized indicator follows the Arduino's commanded supply relay. D-TECT's
**Automatic** supply mode uses that relay. In Manual mode the operator controls the
external supply, so its voltage cannot be inferred from the light.

D-TECT sends `RESULT NONE` at test start and when finishing an order. It sends
`RESULT PASS` or `RESULT FAIL` after the test outputs are off and the verdict is
saved. A stopped or errored attempt leaves both result indicators off. The result
stays visible while the controller heartbeat continues. Reset or watchdog shutdown
clears it. Earlier controllers can still run tests. A15 startup control was introduced in v4. A14 control and `POWERDOWN` require v5.
The app logs a firmware update message in Service → Console when an older controller connects.

Before commissioning with the supply contacts connected, verify each output
with the source isolated. Select the voltages one at a time and verify that only
the corresponding supply channel and the Energized indicator are on. Verify
`SUPPLY OFF` clears them, then use the `RESULT` commands to verify the two result
indicators and confirm both clear on `RESULT NONE`.

## Testing by hand (Arduino Serial Monitor)

1. Upload the sketch, open **Tools → Serial Monitor**.
2. Set the baud rate to **115200** and the line ending to **Newline** (or "Both NL & CR").
3. The monitor resets the board on open; you should see `OK READY DTECT-CTRL v5`.
4. Type commands and check the replies:

```
PING                 -> OK DTECT-CTRL v5
STARTUP              -> OK STARTUP             (A14 and A15 turn on)
STATUS               -> OK STATUS route=NONE supply=OFF phase=0 wd=1234 result=NONE system_relay=ON a14=LOW
ROUTE A 3 20         -> OK ROUTE A 3 20        (RL3, RL20, RL33, RL34 click on)
STATUS               -> OK STATUS route=A 3 20 supply=OFF phase=1 wd=850 result=NONE system_relay=ON a14=LOW
ROUTE B 38           -> OK ROUTE B 38          (A route drops, RL38, RL35, RL36 on)
OPEN                 -> OK OPEN
ROUTE A 17 20        -> ERR A1_RANGE 1-16      (nothing changes)
ROUTE B 36           -> ERR B_RANGE 37-40
FOO                  -> ERR UNKNOWN_CMD
SUPPLY 230           -> OK SUPPLY 230          (D40 and A10 on)
SUPPLY 600           -> OK SUPPLY 600          (D40 off, then D48 and A10 on)
SUPPLY 250           -> ERR BAD_LEVEL
SUPPLY OFF           -> OK SUPPLY OFF
RESULT PASS          -> OK RESULT PASS         (only A8 on)
RESULT FAIL          -> OK RESULT FAIL         (only A9 on)
RESULT NONE          -> OK RESULT NONE
PHASE                -> OK PHASE 1 87          (87 % of the 200 samples were HIGH)
```

5. Watchdog check: send `ROUTE A 1 17`, then type nothing. About 3 s later all
   measurement relays drop and `ERR WATCHDOG` appears. Typing in the monitor by hand is
   usually slower than 3 s, so when testing a route by hand send `PING` or
   `STATUS` every couple of seconds to keep it on.

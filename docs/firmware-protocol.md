# D-TECT relay controller: firmware protocol

Firmware: `firmware/dtect_controller/dtect_controller.ino` (Arduino Mega 2560)
Identifier: `DTECT-CTRL v2`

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
`OK READY DTECT-CTRL v2` (about 1–2 s after opening) before sending commands.

## Unsolicited lines

These are the only lines the firmware sends without being asked:

| Line | When |
|---|---|
| `OK READY DTECT-CTRL v2` | After boot/reset. All relays and supply are OFF. |
| `ERR WATCHDOG` | The watchdog tripped and turned everything OFF (see below). |

The host should treat either as "all outputs are now OFF".

## Commands

| Command | Success reply | Effect |
|---|---|---|
| `PING` | `OK DTECT-CTRL v2` | Nothing. Feeds the watchdog (heartbeat). |
| `ROUTE A <a1> <a2>` | `OK ROUTE A <a1> <a2>` | Opens all 40 relays, waits 50 ms, then closes a1, a2, RL33, RL34 one at a time, 20 ms apart. `a1` = 1–16, `a2` = 17–32. |
| `ROUTE B <b>` | `OK ROUTE B <b>` | Opens all 40 relays, waits 50 ms, then closes b, RL35, RL36 one at a time, 20 ms apart. `b` = 37–40. |
| `OPEN` | `OK OPEN` | All 40 measurement relays OFF. **Does not change the supply** (use `SUPPLY OFF`). |
| `SUPPLY <level>` | `OK SUPPLY <level>` | All supply channels OFF, waits 100 ms, then turns on the single channel for `<level>` (no change if that level is already on). Levels: 115, 230, 300, 400, 500, 600. |
| `SUPPLY OFF` | `OK SUPPLY OFF` | All supply channels OFF. |
| `PHASE` | `OK PHASE <0\|1> <pct>` | Samples the phase-test input (pin 3) every 0.5 ms for 100 ms (200 samples = 5 cycles at 50 Hz). `<pct>` = share of HIGH samples (0–100); the flag is 1 when `pct ≥ 50`. Takes about 100 ms. See [Phase detection](#phase-detection). |
| `STATUS` | `OK STATUS route=<r> supply=<s> phase=<p> wd=<ms>` | Reports state, changes nothing. |

`STATUS` fields:

- `route=NONE`, `route=A <a1> <a2>` (e.g. `route=A 3 20`) or `route=B <b>` (e.g. `route=B 38`).
  The `A`/`B` route value contains spaces, so parse it up to ` supply=`.
- `supply=OFF` or `supply=<level>` (e.g. `supply=230`).
- `phase=0` or `phase=1`.
- `wd=<ms>`: milliseconds since the last valid command, measured *before* this
  `STATUS` resets the timer.

Example: `OK STATUS route=A 3 20 supply=OFF phase=1 wd=842`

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
| `ERR SUPPLY_TABLE` | The supply table points at a channel outside 1–8 (firmware config error) |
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
   So the worst case is 4 measurement relays + 1 supply relay.
5. **Safe boot.** In `setup()` every output pin is latched to its OFF level
   *before* it becomes an output, so neither the relays nor an active-low supply
   module see a glitch at reset. Then `OK READY DTECT-CTRL v2` is printed.
6. **Watchdog**, see next section.

Not enforced by firmware (host's job): the order of SUPPLY vs ROUTE. The host
should normally select the route first and then switch the supply on, and switch
the supply off before changing route, to avoid hot-switching the measurement relays.

## Watchdog

- Any **valid** command (any command that replies `OK ...`) resets the timer.
  `ERR` replies do not.
- If **3000 ms** pass without a valid command **while any relay or supply
  channel is on**, the firmware opens all 40 relays, turns the supply off and
  prints `ERR WATCHDOG` once.
- When everything is already off, the watchdog does nothing (an idle bench can sit
  without heartbeats).
- The Python backend sends `PING` about every 1 s, which keeps a route alive.
  After `ERR WATCHDOG`, the host must re-send `ROUTE`/`SUPPLY` to restore state.

This is a software timeout in `loop()`. It protects against the host or USB link
dying, not against the Mega itself hanging.

## Phase detection

The phase detector's output can dip LOW for part of each AC cycle (near the zero
crossings) even when the windings are in phase, so a single `digitalRead` gave
random OUT results. Instead:

1. **Firmware** — each `PHASE` samples pin 3 over 100 ms (whole mains cycles) and
   reports the percentage of HIGH samples.
2. **App** — sends `PHASE` *Settings › Phase readings averaged* times (default 5,
   i.e. 1000 samples over 0.5 s), averages the percentages and calls the step
   **IN** phase when the average ≥ *In-phase threshold* (default 50 %).

The average is saved with every step (`phase_percent`) and shown next to IN/OUT on
the Run and Results screens, and Service › Read phase shows each reading. Use these
numbers to tune the threshold for the real detector: e.g. if in-phase units read
≈ 70–95 % and reversed ones ≈ 0–10 %, a threshold of 40–50 % has a wide margin.

`STATUS` still reports the instantaneous pin state (`phase=0|1`), for quick checks only.

## Supply table

The input-voltage module is an 8-channel relay board selecting the taps of the
230 V source transformer. It is **active-LOW** (pin LOW = relay ON) and wired to
the even Mega pins D38–D52; the odd pins 39–53 next to them drive RL33–RL40.
One relay per level; CH7 and CH8 are spare and never switched on.

| Level (V) | Module channel | Mega pin |
|---|---|---|
| 115 | CH1 (IN1) | D38 |
| 230 | CH2 (IN2) | D40 |
| 300 | CH3 (IN3) | D42 |
| 400 | CH4 (IN4) | D44 |
| 500 | CH5 (IN5) | D46 |
| 600 | CH6 (IN6) | D48 |
| (spare) | CH7 (IN7) | D50 — always OFF |
| (spare) | CH8 (IN8) | D52 — always OFF |

The configuration sits in one marked block near the top of `dtect_controller.ino`:

```cpp
const bool SUPPLY_ENABLED = true;
const bool SUPPLY_ACTIVE_LOW = true;  // IN low = relay ON
const uint8_t SUPPLY_CH_PINS[8] = { 38, 40, 42, 44, 46, 48, 50, 52 };
const SupplyEntry SUPPLY_TABLE[] = { { 115, 1 }, { 230, 2 }, ... { 600, 6 } };
```

Switching rules:

- `SUPPLY <level>` turns every channel OFF, waits **100 ms**, then turns on the one
  channel for that level. Two taps of the source transformer are never connected
  together.
- `SUPPLY <level>` for the level that is already on changes nothing (no dropout
  and no second inrush) and still replies `OK SUPPLY <level>`.
- At boot each pin is set HIGH (= OFF) *before* it becomes an output, so the
  module never sees a LOW pulse during reset. While the Mega is in its bootloader
  the pins float, which the module's input pull-ups read as OFF.
- The watchdog and the app's STOP button both turn the supply OFF.

Setting `SUPPLY_ENABLED = false` makes every `SUPPLY` command reply
`ERR SUPPLY_NOT_CONFIGURED` (the pins are still held OFF).

Before the first energized run, test with the module's contacts **disconnected
from the source transformer**: `SUPPLY 115` … `SUPPLY 600` must light IN1…IN6
in order, one at a time, and `SUPPLY OFF` must turn all of them off.

## Testing by hand (Arduino Serial Monitor)

1. Upload the sketch, open **Tools → Serial Monitor**.
2. Set the baud rate to **115200** and the line ending to **Newline** (or "Both NL & CR").
3. The monitor resets the board on open; you should see `OK READY DTECT-CTRL v2`.
4. Type commands and check the replies:

```
PING                 -> OK DTECT-CTRL v2
STATUS               -> OK STATUS route=NONE supply=OFF phase=0 wd=1234
ROUTE A 3 20         -> OK ROUTE A 3 20        (RL3, RL20, RL33, RL34 click on)
STATUS               -> OK STATUS route=A 3 20 supply=OFF phase=1 wd=850
ROUTE B 38           -> OK ROUTE B 38          (A route drops, RL38, RL35, RL36 on)
OPEN                 -> OK OPEN
ROUTE A 17 20        -> ERR A1_RANGE 1-16      (nothing changes)
ROUTE B 36           -> ERR B_RANGE 37-40
FOO                  -> ERR UNKNOWN_CMD
SUPPLY 230           -> OK SUPPLY 230          (module CH2 / D40 on)
SUPPLY 600           -> OK SUPPLY 600          (CH2 off, 100 ms, CH6 / D48 on)
SUPPLY 250           -> ERR BAD_LEVEL
SUPPLY OFF           -> OK SUPPLY OFF
PHASE                -> OK PHASE 1 87          (87 % of the 200 samples were HIGH)
```

5. Watchdog check: send `ROUTE A 1 17`, then type nothing. About 3 s later all
   relays drop and `ERR WATCHDOG` appears. Typing in the monitor by hand is
   usually slower than 3 s, so when testing a route by hand send `PING` or
   `STATUS` every couple of seconds to keep it on.

# Bench hardware

Terminal PCB: `HV12-1A85-C84` (schematic `02_Design/HV12-1A85-C84_17_34_2026_07_17_Terminal_PCB.pdf`).
All 40 relays were verified one by one on 2026-10-20 — see
[AAATB_Relay_Test_Map.xlsx](AAATB_Relay_Test_Map.xlsx).

## Relay card (RL1–RL40, Arduino Mega, HIGH = on)

| Relays | Role | Header | Output terminal | App group |
|---|---|---|---|---|
| RL1–RL16 | Secondary **start** 1–16 → voltmeter + | J41 (1–8), J40 (1–8) | J5–J20 | A1 |
| RL17–RL32 | Secondary **end / loop** 1–16 → voltmeter − | J39 (1–8), J38 (1–8) | J21–J36 | A2 |
| RL33, RL34 | Secondary measurement: voltmeter + phase test 1/2 | J37-1, J37-2 | VS2/PH2, VS_2/PH_2 | gates for A routes |
| RL35, RL36 | Primary loop measurement: voltmeter + phase test 1/2 | J46-5 (RLP2), J46-6 (RLP1) | MES1, MES2 | gates for B routes |
| RL37–RL40 | Primary loop 1–4 (energized-winding taps) | J46-4…J46-1 (RLP3…RLP6) | P1–P4 | B |

Notes from the schematic:
- RL35 is driven by net **RLP2** and RL36 by **RLP1** (swapped against the numbering).
- J46 pin numbering is reversed against the net names (pin 1 = RLP6).
- J3 carries nets "RL41"/"RL42" but no relays exist for them on this board.

A **route** is what the app asks for; the firmware switches the gates itself:

| Route | Relays on | Measures |
|---|---|---|
| `ROUTE A a1 a2` | a1 (1–16) + a2 (17–32) + 33 + 34 | a winding start→end or start→tap |
| `ROUTE B b` | b (37–40) + 35 + 36 | a tap of the energized winding (its start is hard-wired to the + bus) |

Only one route can be on at a time (max 4 relays + 1 supply relay). This also
avoids the controller freeze seen when all 40 relays were switched on together.

### Mega pin map (from the verified test sketch)

| Relay | Pin | Relay | Pin | Relay | Pin | Relay | Pin |
|---|---|---|---|---|---|---|---|
| 1 | A0 | 11 | 10 | 21 | 18 | 31 | 35 |
| 2 | A1 | 12 | 9 | 22 | 19 | 32 | 37 |
| 3 | A2 | 13 | 8 | 23 | 20 | 33 | 39 |
| 4 | A3 | 14 | 7 | 24 | 21 | 34 | 41 |
| 5 | A4 | 15 | 6 | 25 | 23 | 35 | 43 |
| 6 | A5 | 16 | 5 | 26 | 25 | 36 | 45 |
| 7 | A6 | 17 | 14 | 27 | 27 | 37 | 47 |
| 8 | A7 | 18 | 15 | 28 | 29 | 38 | 49 |
| 9 | 12 | 19 | 16 | 29 | 31 | 39 | 51 |
| 10 | 11 | 20 | 17 | 30 | 33 | 40 | 53 |

Phase-detect input: **pin 3** (HIGH = in phase).

## Input supply and indicators — 16-channel relay card

Selects the tap of the 230 V → 115/230/300/400/500/600 V source transformer.
The card is **active-LOW** (pin LOW = relay ON), with one relay per voltage level.

| Level | 115 V | 230 V | 300 V | 400 V | 500 V | 600 V |
|---|---|---|---|---|---|---|
| Mega pin | D38 | D40 | D42 | D44 | D46 | D48 |

| Indicator | Mega pin | When it lights |
|---|---|---|
| Energized | A8 | The Arduino has selected a supply relay |
| Pass | A9 | D-TECT saved a passing result |
| Fail | A10 | D-TECT saved a failing result |

The Energized light reports the commanded relay state. Confirm physical voltage
using the bench's voltage measurement and isolation procedures. Pass and Fail
clear when the next test starts or the operator finishes the order. Controller
reset and watchdog shutdown clear all three indicators.

Channel 16 on this card uses **A15**. At D-TECT startup, the app tells the Arduino
to energize it after the controller handshake. The relay stays on independently
of the test outputs. The measurement bank's RL16 uses **D5** for the secondary
winding start route.

The external system relay uses **A14** and is active-HIGH. D-TECT turns it on
when it connects to the Arduino and turns it off before system shutdown.

The firmware switches it (`SUPPLY_ENABLED = true`, details in
[firmware-protocol.md](firmware-protocol.md#supply-table)). In the app, Settings ›
Input supply → **Automatic** lets the app select the level from the recipe; **Manual**
leaves it to the operator. Either way V1 must read within ±10 % of the level.

## Meters — UNI-T UT61B+ (USB-HID, WCH bridge 1a86:e429)

| Channel | Serial | Measures |
|---|---|---|
| V1 | `201975524A08` | input / energizing voltage |
| V2 | `201929524E08` | measured winding (through the relay card) |

Both meters must be in **AC V** mode. Assignment is by serial in Settings, so
moving a USB cable to another port does not swap them. Check with
`python tools/read_dual_continuous.py`.

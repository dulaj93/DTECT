#!/usr/bin/env python3
"""Step through every relay route on the D-TECT controller (firmware dtect_controller v2).

For bench bring-up: closes one route at a time so you can watch each relay and
its LED, using the same protocol the app uses. Stop the D-TECT app first — only
one program can use the serial port.

    python tools/relay_click_test.py COM5            # A routes 1+17 … 16+32 (all 32 + gates 33/34), then B 37 … 40 (+ gates 35/36)
    python tools/relay_click_test.py COM5 --hold 2   # 2 s per route

Press Ctrl+C at any time: everything is opened before exiting.
"""
import argparse
import sys
import time

import serial


def command(port: serial.Serial, text: str) -> str:
    port.write((text + "\n").encode("ascii"))
    deadline = time.time() + 2.0
    while time.time() < deadline:
        line = port.readline().decode("ascii", "replace").strip()
        if line.startswith(("OK", "ERR")) and not line.startswith(("OK READY", "ERR WATCHDOG")):
            return line
    return "NO REPLY"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("port", help="serial port of the Mega, e.g. COM5 or /dev/ttyACM0")
    ap.add_argument("--hold", type=float, default=1.0, help="seconds each route stays closed (max 2.5 — watchdog is 3 s)")
    args = ap.parse_args()
    hold = min(args.hold, 2.5)

    with serial.Serial(args.port, 115200, timeout=0.2) as port:
        time.sleep(2.2)                      # the Mega resets when the port opens
        port.reset_input_buffer()
        print("PING ->", command(port, "PING"))
        routes = [f"ROUTE A {n} {16 + n}" for n in range(1, 17)]
        routes += [f"ROUTE B {b}" for b in range(37, 41)]
        try:
            for r in routes:
                print(f"{r:<16} -> {command(port, r)}")
                time.sleep(hold)
            print("OPEN ->", command(port, "OPEN"))
        except KeyboardInterrupt:
            print("\nStopped.")
        finally:
            command(port, "OPEN")
            command(port, "SUPPLY OFF")


if __name__ == "__main__":
    sys.exit(main())

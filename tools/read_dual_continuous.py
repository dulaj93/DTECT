#!/usr/bin/env python3
"""Continuously read TWO UNI-T UT61B+ multimeters (V1 + V2) side by side over USB.

Works like read_continuous.py, but for the two-meter bench: V1 is the
energizing (primary) meter and V2 the measurement (secondary) meter. Each
meter is polled in its own thread, so one meter stalling or being unplugged
does not freeze the other's readings.

Which meter is V1/V2 is chosen by serial number, in this order:
    1. --v1 / --v2 arguments
    2. V1_UT61_SERIAL / V2_UT61_SERIAL environment variables (or .env)
    3. otherwise: the remaining meters in USB-path order (V1 first)

Examples:
    python read_dual_continuous.py                 # print both ~2x/second
    python read_dual_continuous.py -i 1.0          # one line per second
    python read_dual_continuous.py --v1 201975524A08 --v2 201929524E08

Press Ctrl+C to stop.
"""
import argparse
import os
import sys
import threading
import time
from datetime import datetime

import hid

# The driver lives in the backend package (backend/dtect/hardware/ut61).
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend"))
from dtect.hardware.ut61 import UT61EPLUS  # noqa: E402

# Known USB-HID bridges used by the UNI-T "+" DMM family.
BRIDGES = {
    (0x1a86, 0xE429): "WCH",      # UT61B+
    (0x10c4, 0xEA80): "CP2110",   # UT61E+ and most other models
}

STALE_AFTER = 3.0   # s without an answer before a meter is shown as STALE


class MeterReader(threading.Thread):
    """Polls one meter in the background and keeps its latest reading."""

    def __init__(self, label, dev_info, interval):
        super().__init__(daemon=True, name=f"{label}-reader")
        self.label = label
        self.info = dev_info
        self.serial = dev_info.get("serial_number") or "?"
        self.interval = interval
        self.latest = None        # last Measurement
        self.last_ts = 0.0        # time of last good answer
        self.error = None
        self.good = 0
        self.bad = 0
        self._stop_event = threading.Event()

    def run(self):
        is_wch = BRIDGES[(self.info["vendor_id"], self.info["product_id"])] == "WCH"
        try:
            dmm = UT61EPLUS(path=self.info["path"], is_wch=is_wch)
        except Exception as exc:
            self.error = f"open failed: {exc}"
            return
        try:
            while not self._stop_event.is_set():
                try:
                    m = dmm.takeMeasurement()
                except Exception as exc:
                    self.error = f"read failed: {exc}"
                    return
                if m is None:
                    self.bad += 1          # checksum mismatch / partial read
                else:
                    self.good += 1
                    self.latest = m
                    self.last_ts = time.time()
                self._stop_event.wait(self.interval)
        finally:
            try:
                dmm.dev.close()
            except Exception:
                pass

    def stop(self):
        self._stop_event.set()

    def describe(self):
        """Fixed-width text for the latest reading of this meter."""
        if self.error:
            return f"ERROR ({self.error})"
        m = self.latest
        if m is None:
            return "waiting..."
        value = "OL" if m.overload else f"{m.value} {m.unit}"
        flags = " ".join(f for f, on in (("DC", m.isDC), ("HOLD", m.isHold),
                                        ("REL", m.isRel), ("BATT", m.hasBatteryWarning)) if on)
        text = f"{m.mode:>5} {value:>12} {flags}"
        if time.time() - self.last_ts > STALE_AFTER:
            text += " STALE"
        return text


def load_dotenv_serials():
    """Pick up V1/V2 serials from .env when python-dotenv is installed."""
    try:
        from dotenv import load_dotenv
        load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".env"))
    except ImportError:
        pass
    return os.getenv("V1_UT61_SERIAL") or None, os.getenv("V2_UT61_SERIAL") or None


def assign_meters(devices, v1_serial, v2_serial):
    """Return (v1_info, v2_info) — pinned serials first, then USB-path order."""
    remaining = list(devices)

    def take(serial):
        for d in remaining:
            if d.get("serial_number") == serial:
                remaining.remove(d)
                return d
        print(f"WARNING: meter with serial {serial} not found", file=sys.stderr)
        return None

    v1 = take(v1_serial) if v1_serial else None
    v2 = take(v2_serial) if v2_serial else None
    if v1 is None and remaining:
        v1 = remaining.pop(0)
    if v2 is None and remaining:
        v2 = remaining.pop(0)
    return v1, v2


def main():
    parser = argparse.ArgumentParser(
        description="Continuously read two UT61B+ multimeters (V1 + V2) over USB.")
    parser.add_argument("-i", "--interval", type=float, default=0.5,
                        help="seconds between printed lines (default: 0.5)")
    parser.add_argument("--v1", help="serial number of the V1 (energizing) meter")
    parser.add_argument("--v2", help="serial number of the V2 (measurement) meter")
    args = parser.parse_args()

    env_v1, env_v2 = load_dotenv_serials()
    v1_serial = args.v1 or env_v1
    v2_serial = args.v2 or env_v2

    devices = sorted((d for d in hid.enumerate()
                      if (d["vendor_id"], d["product_id"]) in BRIDGES),
                     key=lambda d: d.get("path") or b"")
    print(f"Found {len(devices)} UNI-T meter(s):", file=sys.stderr)
    for d in devices:
        print(f"  sn={d.get('serial_number')}  "
              f"{BRIDGES[(d['vendor_id'], d['product_id'])]} bridge", file=sys.stderr)
    if not devices:
        print("No meter found - check the USB cables and that the meters are on.",
              file=sys.stderr)
        sys.exit(1)

    v1_info, v2_info = assign_meters(devices, v1_serial, v2_serial)
    readers = [MeterReader(label, info, min(args.interval, 0.2))
               for label, info in (("V1", v1_info), ("V2", v2_info)) if info]
    for r in readers:
        print(f"{r.label} = sn {r.serial}", file=sys.stderr)
        r.start()
    if len(readers) < 2:
        print("Only one meter available - showing it alone.", file=sys.stderr)
    print("Reading... press Ctrl+C to stop.\n", file=sys.stderr)

    header = "  ".join(f"{r.label} ({r.serial})".ljust(32) for r in readers)
    print(f"{'time':<15} {header}")
    try:
        while True:
            time.sleep(args.interval)
            ts = datetime.now()
            row = "  ".join(r.describe().ljust(32) for r in readers)
            print(f"{ts:%H:%M:%S.%f}"[:-3] + f"    {row}")
    except KeyboardInterrupt:
        print("\nStopped.", file=sys.stderr)
        for r in readers:
            r.stop()
            print(f"{r.label} sn {r.serial}: {r.good} good, {r.bad} bad reads", file=sys.stderr)


if __name__ == "__main__":
    main()

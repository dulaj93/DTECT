"""
Voltmeters V1 (energizing / input side) and V2 (measurement side).

Real meters are UNI-T UT61B+ over USB-HID, polled in a background thread each.
Both real and simulated meters expose the same small API:

    status()                      -> dict for the UI
    latest()                      -> float | None   (volts, None if not fresh)
    wait_average(n, since, t_out) -> float | None   (mean of n readings taken after `since`)
"""
from __future__ import annotations

import logging
import threading
import time
from collections import deque
from typing import Callable, Dict, List, Optional

log = logging.getLogger(__name__)

try:
    import hid  # hidapi package
    _HID_OK = True
except ImportError:  # pragma: no cover - depends on the machine
    hid = None
    _HID_OK = False

BRIDGES = {(0x1a86, 0xE429): "WCH", (0x10c4, 0xEA80): "CP2110"}
VOLTAGE_MODES = {"ACV", "DCV", "ACmV", "DCmV", "AC/DC", "LPF", "AC+DC", "LozV"}
STALE_S = 3.0


def list_ut61() -> List[dict]:
    """Every UNI-T meter plugged in, sorted by USB path."""
    if not _HID_OK:
        return []
    try:
        devs = [d for d in hid.enumerate() if (d["vendor_id"], d["product_id"]) in BRIDGES]
    except Exception as exc:  # pragma: no cover
        log.warning("HID enumerate failed: %s", exc)
        return []
    devs.sort(key=lambda d: d.get("path") or b"")
    return [{"serial": d.get("serial_number") or "", "path": d["path"],
             "bridge": BRIDGES[(d["vendor_id"], d["product_id"])]} for d in devs]


class MeterBase:
    """Sample buffer + the shared API. Subclasses call _push() with each reading."""

    def __init__(self, channel: str, serial: str = "") -> None:
        self.channel = channel
        self.serial = serial
        self._lock = threading.Lock()
        self._samples: deque = deque(maxlen=200)    # (timestamp, volts)
        self._last_answer = 0.0
        self._mode: Optional[str] = None
        self._overload = False
        self._display = ""
        self.error: Optional[str] = None

    # subclasses
    def start(self) -> None: ...
    def stop(self) -> None: ...

    @property
    def simulated(self) -> bool:
        return False

    def _push(self, volts: Optional[float], mode: str, overload: bool, display: str) -> None:
        now = time.time()
        with self._lock:
            self._last_answer = now
            self._mode, self._overload, self._display = mode, overload, display
            if volts is not None:
                self._samples.append((now, volts))
            self.error = None

    def responding(self) -> bool:
        return time.time() - self._last_answer < STALE_S

    def latest(self) -> Optional[float]:
        with self._lock:
            if not self._samples or time.time() - self._samples[-1][0] > STALE_S:
                return None
            return self._samples[-1][1]

    def wait_average(self, n: int, since: float, timeout: float = 10.0,
                     abort: Optional[Callable[[], bool]] = None) -> Optional[float]:
        """Mean of the first n voltage readings taken after `since` (None on timeout/abort)."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            if abort and abort():
                return None
            with self._lock:
                fresh = [v for t, v in self._samples if t > since]
            if len(fresh) >= n:
                return sum(fresh[:n]) / n
            time.sleep(0.05)
        return None

    def status(self) -> dict:
        v = self.latest()
        return {
            "channel": self.channel, "serial": self.serial, "simulated": self.simulated,
            "connected": self.responding(), "value": v, "mode": self._mode,
            "overload": self._overload and self.responding(), "display": self._display,
            "voltage_mode": self._mode in VOLTAGE_MODES if self._mode else None,
            "error": self.error,
        }


class UT61Meter(MeterBase):
    POLL_S = 0.2
    RETRY_S = 2.0

    def __init__(self, channel: str, device: dict) -> None:
        super().__init__(channel, device["serial"])
        self._device = device
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True, name=f"meter-{self.channel}")
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2.0)

    def _loop(self) -> None:
        from dtect.hardware.ut61 import UT61EPLUS
        dmm = None
        while not self._stop.is_set():
            try:
                if dmm is None:
                    dmm = UT61EPLUS(path=self._device["path"], is_wch=self._device["bridge"] == "WCH")
                m = dmm.takeMeasurement()
                if m is not None:
                    volts = None
                    if m.mode in VOLTAGE_MODES and not m.overload:
                        volts = float(m.value)
                    self._push(volts, m.mode, m.overload, "OL" if m.overload else f"{m.display} {m.display_unit}")
                self._stop.wait(self.POLL_S)
            except Exception as exc:
                self.error = f"{type(exc).__name__}: {exc}"
                log.warning("Meter %s (%s): %s", self.channel, self.serial, self.error)
                try:
                    if dmm is not None:
                        dmm.dev.close()
                except Exception:
                    pass
                dmm = None
                self._stop.wait(self.RETRY_S)
        if dmm is not None:
            try:
                dmm.dev.close()
            except Exception:
                pass


class MissingMeter(MeterBase):
    """Placeholder when the configured meter is not plugged in."""

    def __init__(self, channel: str, serial: str, reason: str) -> None:
        super().__init__(channel, serial)
        self.error = reason


def open_meters(v1_serial: str, v2_serial: str) -> Dict[str, MeterBase]:
    """Open V1 and V2 by serial; unpinned channels take the remaining meters in USB order."""
    devices = list_ut61()
    remaining = list(devices)

    def take(serial: str) -> Optional[dict]:
        for d in remaining:
            if d["serial"] == serial:
                remaining.remove(d)
                return d
        return None

    chosen = {"v1": take(v1_serial) if v1_serial else None,
              "v2": take(v2_serial) if v2_serial else None}
    for ch, pinned in (("v1", v1_serial), ("v2", v2_serial)):
        if chosen[ch] is None and not pinned and remaining:
            chosen[ch] = remaining.pop(0)

    meters: Dict[str, MeterBase] = {}
    for ch, pinned in (("v1", v1_serial), ("v2", v2_serial)):
        d = chosen[ch]
        if d is None:
            why = (f"Meter {pinned} not found" if pinned else
                   "No meter connected" if _HID_OK else "hidapi is not installed")
            meters[ch] = MissingMeter(ch, pinned, why)
        else:
            meters[ch] = UT61Meter(ch, d)
    return meters

"""
Relay controller (Arduino Mega) over USB serial.

Protocol — one line per command, every reply is one line starting OK or ERR
(see docs/firmware-protocol.md):

    PING                -> OK DTECT-CTRL v5
    STARTUP             -> OK STARTUP          (A15 on v4; A14 and A15 on v5)
    POWERDOWN           -> OK POWERDOWN        (de-energizes A14 and test outputs on v5)
    ROUTE A <a1> <a2>   -> OK ROUTE A a1 a2     (firmware adds gates 33/34)
    ROUTE B <b>         -> OK ROUTE B b         (firmware adds gates 35/36)
    OPEN                -> OK OPEN
    SUPPLY <level|OFF>  -> OK SUPPLY ...        (ERR SUPPLY_NOT_CONFIGURED until set up)
    RESULT <NONE|PASS|FAIL> -> OK RESULT ...    (firmware v3)
    PHASE               -> OK PHASE 1|0 <% HIGH over 100 ms>
    STATUS              -> OK STATUS route=.. supply=.. phase=.. wd=..

The firmware opens everything on its own if it hears nothing for 3 s, so the
bench sends PING as a heartbeat. It may also print an unsolicited
"ERR WATCHDOG" line, which is logged and skipped while waiting for a reply.
"""
from __future__ import annotations

import logging
import threading
import time
from collections import deque
from typing import List, Optional

from dtect.domain.routing import Route

log = logging.getLogger(__name__)

try:
    import serial
    import serial.tools.list_ports
    _SERIAL_OK = True
except ImportError:  # pragma: no cover
    serial = None
    _SERIAL_OK = False

ARDUINO_VIDS = {0x2341, 0x2A03, 0x1A86, 0x0403, 0x10C4}   # Arduino, clones (CH340, FTDI, CP210x)
IDENT = "DTECT-CTRL"
STARTUP_FIRMWARE = "DTECT-CTRL v4"
SYSTEM_RELAY_FIRMWARE = "DTECT-CTRL v5"


class BoardError(RuntimeError):
    pass


class CommLog:
    """Last few hundred lines of traffic, shown in Service › Console."""

    def __init__(self) -> None:
        self._lines: deque = deque(maxlen=400)
        self._seq = 0
        self._lock = threading.Lock()

    def add(self, direction: str, text: str) -> None:
        with self._lock:
            self._seq += 1
            self._lines.append({"seq": self._seq, "t": time.time(), "dir": direction, "text": text})

    def since(self, seq: int = 0) -> List[dict]:
        with self._lock:
            return [l for l in self._lines if l["seq"] > seq]


def list_ports() -> List[dict]:
    if not _SERIAL_OK:
        return []
    return [{"device": p.device, "description": p.description, "vid": p.vid, "pid": p.pid,
             "serial": p.serial_number} for p in serial.tools.list_ports.comports()]


class SerialRelayBoard:
    REPLY_TIMEOUT_S = 2.0
    BOOT_WAIT_S = 2.2        # the Mega resets when the port opens

    def __init__(self, log_: CommLog) -> None:
        self._ser = None
        self._lock = threading.Lock()
        self.port: Optional[str] = None
        self.ident: Optional[str] = None
        self.watchdog_tripped = False
        self._reset_detected = False
        self.log = log_

    @property
    def simulated(self) -> bool:
        return False

    @property
    def connected(self) -> bool:
        return self._ser is not None

    # ── connection ──────────────────────────────────────────────────────
    def connect(self, port: str = "", baud: int = 115200) -> bool:
        if not _SERIAL_OK:
            raise BoardError("pyserial is not installed")
        candidates = [port] if port else self._candidates()
        if not candidates:
            raise BoardError("No serial ports found — is the controller plugged in?")
        last = None
        for dev in candidates:
            try:
                self._open(dev, baud)
                reply = self.command("PING")
                if IDENT not in reply:
                    raise BoardError(f"{dev} answered '{reply}', not the D-TECT controller")
                ident = reply[3:].strip()
                if ident in (STARTUP_FIRMWARE, SYSTEM_RELAY_FIRMWARE):
                    self.enable_startup_relays()
                else:
                    message = f"{ident}: relay 16 on A15 requires {STARTUP_FIRMWARE} firmware"
                    self.log.add("sys", message)
                    log.warning("%s", message)
                self.ident = ident
                self.port = dev
                log.info("Relay controller on %s: %s", dev, self.ident)
                return True
            except Exception as exc:
                last = exc
                self.close()
        raise BoardError(f"Controller not found ({last})")

    def _candidates(self) -> List[str]:
        ports = list_ports()
        ports.sort(key=lambda p: (p["vid"] not in ARDUINO_VIDS, p["device"]))
        return [p["device"] for p in ports]

    def _open(self, dev: str, baud: int) -> None:
        self.log.add("sys", f"open {dev} @ {baud}")
        self._ser = serial.Serial(dev, baud, timeout=0.2, write_timeout=1.0)
        time.sleep(self.BOOT_WAIT_S)
        self._drain()

    def close(self) -> None:
        with self._lock:
            if self._ser is not None:
                try:
                    self._ser.close()
                except Exception:
                    pass
            self._ser = None

    def _drain(self) -> None:
        while self._ser is not None and self._ser.in_waiting:
            line = self._ser.readline().decode("ascii", "replace").strip()
            if line:
                self.log.add("rx", line)

    # ── commands ────────────────────────────────────────────────────────
    def command(self, cmd: str) -> str:
        """Send one command, return its OK/ERR reply line. Raises BoardError on ERR/timeout."""
        with self._lock:
            if self._ser is None:
                raise BoardError("Controller not connected")
            try:
                self._ser.write((cmd + "\n").encode("ascii"))
                if cmd != "PING":
                    self.log.add("tx", cmd)
                deadline = time.time() + self.REPLY_TIMEOUT_S
                while time.time() < deadline:
                    line = self._ser.readline().decode("ascii", "replace").strip()
                    if not line:
                        continue
                    if line.startswith("ERR WATCHDOG"):
                        self.watchdog_tripped = True
                        self.log.add("rx", line)
                        continue
                    if line.startswith("OK READY"):          # boot banner after a reset
                        self._reset_detected = True
                        self.log.add("rx", line)
                        continue
                    if line.startswith(("OK", "ERR")):
                        if cmd != "PING":
                            self.log.add("rx", line)
                        if line.startswith("ERR"):
                            raise BoardError(line)
                        return line
                    self.log.add("rx", line)
            except BoardError:
                raise
            except Exception as exc:                 # port vanished, USB reset …
                self.log.add("sys", f"I/O error: {exc}")
                try:
                    self._ser.close()
                except Exception:
                    pass
                self._ser = None
                raise BoardError(f"Controller connection lost: {exc}") from exc
            raise BoardError(f"No reply to '{cmd}'")

    def ping(self) -> None:
        self.command("PING")
        if self._reset_detected and self.ident in (STARTUP_FIRMWARE, SYSTEM_RELAY_FIRMWARE):
            self.enable_startup_relays()
            log.info("Restored startup relays after controller reset on %s", self.port)

    def route(self, route: Optional[Route]) -> None:
        if route is None:
            self.command("OPEN")
        elif route.kind == "A":
            self.command(f"ROUTE A {route.a1} {route.a2}")
        else:
            self.command(f"ROUTE B {route.b}")

    def open_all(self) -> None:
        self.command("OPEN")

    def supply(self, level: Optional[int]) -> None:
        self.command(f"SUPPLY {level}" if level else "SUPPLY OFF")

    def set_result_indicator(self, verdict: str | None) -> None:
        if self.ident in ("DTECT-CTRL v3", STARTUP_FIRMWARE, SYSTEM_RELAY_FIRMWARE):
            command = f"RESULT {verdict or 'NONE'}"
            if self.command(command) != f"OK {command}":
                raise BoardError("Controller did not confirm the result indicator")

    def enable_startup_relays(self) -> None:
        if self.command("STARTUP") != "OK STARTUP":
            raise BoardError("Controller did not confirm startup relay activation")
        self._reset_detected = False

    def disable_system_relay(self) -> bool:
        if self.ident != SYSTEM_RELAY_FIRMWARE:
            return False
        if self.command("POWERDOWN") != "OK POWERDOWN":
            raise BoardError("Controller did not confirm that relay A14 is off")
        return True

    def phase_percent(self) -> Optional[float]:
        """Share of HIGH samples (0–100) on the phase input over one 100 ms PHASE window."""
        parts = self.command("PHASE").split()  # "OK PHASE 1 87" (older firmware: "OK PHASE 1")
        try:
            if len(parts) >= 4:
                return float(parts[3])
            return {"1": 100.0, "0": 0.0}.get(parts[2])
        except (IndexError, ValueError):
            return None

    def status(self) -> str:
        return self.command("STATUS")

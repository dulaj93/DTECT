"""
Bench — one object that owns the relay controller, the input supply and the two
meters, keeps the controller's watchdog fed, and reconnects after USB hiccups.

Everything else (test runner, API) talks to the hardware only through here.
"""
from __future__ import annotations

import logging
import threading
import time
from contextlib import contextmanager
from typing import Optional

from dtect.config import Settings
from dtect.domain.recipe import Recipe
from dtect.domain.routing import Route
from dtect.hardware.meters import MeterBase, list_ut61, open_meters
from dtect.hardware.relay_board import BoardError, CommLog, SerialRelayBoard, list_ports
from dtect.hardware.simulator import SimMeter, SimRelayBoard, SimWorld

log = logging.getLogger(__name__)


class Bench:
    RECONNECT_S = 5.0

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.comm = CommLog()
        self.world = SimWorld()
        self.board = None
        self.meters: dict = {}
        self.board_error: Optional[str] = None
        self.route_now: Optional[Route] = None
        self.supply_now: Optional[int] = None
        self.shutdown_failed = True
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._busy = threading.Lock()      # serialises connect vs. heartbeat

    # ── lifecycle ───────────────────────────────────────────────────────
    @property
    def simulated(self) -> bool:
        return self.settings.hardware.simulate

    def start(self) -> None:
        if self.simulated:
            self.board = SimRelayBoard(self.world, self.comm)
            self.meters = {"v1": SimMeter("v1", self.world), "v2": SimMeter("v2", self.world)}
        else:
            self.board = SerialRelayBoard(self.comm)
            self.meters = open_meters(self.settings.meters.v1_serial, self.settings.meters.v2_serial)
        for m in self.meters.values():
            m.start()
        self._stop.clear()
        self._thread = threading.Thread(target=self._keepalive, daemon=True, name="bench")
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=3.0)
        self.safe_off()
        if not self.simulated and self.board and self.board.connected:
            try:
                self.board.disable_system_relay()
            except BoardError as exc:
                log.warning("Could not turn off system relay A14: %s", exc)
        for m in self.meters.values():
            m.stop()
        if self.board:
            self.board.close()

    def restart(self, settings: Settings) -> None:
        self.stop()
        self.settings = settings
        self.start()

    def _keepalive(self) -> None:
        next_try = 0.0
        while not self._stop.is_set():
            hs = self.settings.hardware
            with self._busy:
                if not self.board.connected:
                    if time.time() >= next_try:
                        try:
                            self.board.connect(hs.relay_port, hs.relay_baud)
                            self.board_error = None
                            self.safe_off()
                        except Exception as exc:
                            self.board_error = str(exc)
                            next_try = time.time() + self.RECONNECT_S
                else:
                    try:
                        self.board.ping()
                    except BoardError as exc:
                        self.board_error = str(exc)
                        log.warning("Heartbeat failed: %s", exc)
            self._stop.wait(hs.heartbeat_s)

    # ── hardware actions (raise BoardError on failure) ──────────────────
    def require_board(self):
        if not self.board or not self.board.connected:
            raise BoardError(self.board_error or "Relay controller not connected")
        return self.board

    @contextmanager
    def system_poweroff(self):
        """Turn off A14 before scheduling OS shutdown and prevent USB reconnects."""
        with self._busy:
            board = None if self.simulated else self.require_board()
            relay_disabled = board is not None and board.disable_system_relay()
            try:
                yield
            except Exception:
                if relay_disabled:
                    try:
                        board.enable_startup_relays()
                    except BoardError:
                        self.shutdown_failed = True
                        log.exception("Could not restore system relay A14 after shutdown was refused")
                raise
            if board is not None:
                self._stop.set()

    def route(self, route: Optional[Route]) -> None:
        self.require_board().route(route)
        self.route_now = route

    def open_all(self) -> None:
        self.require_board().open_all()
        self.route_now = None

    def set_supply(self, level: Optional[int]) -> None:
        """Switch the input tap. In manual mode the operator does it; nothing is sent."""
        if self.settings.supply.mode == "auto":
            self.require_board().supply(level)
        elif self.simulated:
            self.world.manual_supply = level
        self.supply_now = level

    def set_result_indicator(self, verdict: str | None) -> None:
        if self.board is not None:
            self.board.set_result_indicator(verdict)

    def phase_reading(self) -> dict:
        """Average several PHASE windows; in phase if the mean share of HIGH ≥ threshold.

        Returns {"in_phase": bool | None, "percent": float | None, "readings": [...]};
        in_phase is None if the controller gave no usable answer.
        """
        rs = self.settings.run
        board = self.require_board()
        readings = [p for p in (board.phase_percent() for _ in range(max(1, rs.phase_samples)))
                    if p is not None]
        if not readings:
            return {"in_phase": None, "percent": None, "readings": []}
        pct = sum(readings) / len(readings)
        return {"in_phase": pct >= rs.phase_threshold_percent, "percent": round(pct, 1),
                "readings": readings}

    def phase(self) -> Optional[bool]:
        return self.phase_reading()["in_phase"]

    def safe_off(self) -> bool:
        """Request supply off and open relays, and report whether both commands succeeded."""
        ok = True
        for action in (lambda: self.set_supply(None), self.open_all):
            try:
                action()
            except Exception as exc:
                ok = False
                log.warning("safe_off: %s", exc)
        self.shutdown_failed = not ok
        return ok

    def use_recipe(self, recipe: Recipe) -> None:
        """Tell the simulator which transformer is connected (no-op on the real bench)."""
        self.world.set_recipe(recipe)

    def meter(self, channel: str) -> MeterBase:
        return self.meters[channel]

    # ── status for the UI ───────────────────────────────────────────────
    def status(self) -> dict:
        b = self.board
        r = self.route_now
        return {
            "simulated": self.simulated,
            "shutdown_failed": self.shutdown_failed,
            "board": {
                "connected": bool(b and b.connected), "port": getattr(b, "port", None),
                "ident": getattr(b, "ident", None), "error": None if b and b.connected else self.board_error,
                "watchdog_tripped": getattr(b, "watchdog_tripped", False),
            },
            "route": r.to_json() if r else None,
            "supply": {"mode": self.settings.supply.mode, "level": self.supply_now},
            "v1": self.meters["v1"].status() if "v1" in self.meters else None,
            "v2": self.meters["v2"].status() if "v2" in self.meters else None,
        }

    @staticmethod
    def discover() -> dict:
        """Ports and meters currently plugged in (Settings screen)."""
        return {"ports": list_ports(),
                "meters": [{"serial": d["serial"], "bridge": d["bridge"]} for d in list_ut61()]}

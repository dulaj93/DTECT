"""
Hardware simulator — a fake controller and two fake meters that behave like the
bench, so the whole app runs on any PC without hardware.

The simulated "world" knows the active recipe: V1 reads the applied input
voltage, V2 reads the nominal voltage of whatever the current route connects,
scaled by the same ratio as the real transformer would, plus a little noise.
"""
from __future__ import annotations

import random
import threading
import time
from typing import Dict, Optional, Tuple

from dtect.domain.recipe import Recipe
from dtect.domain.routing import Route
from dtect.domain.sequence import build_steps
from dtect.hardware.meters import MeterBase
from dtect.hardware.relay_board import BoardError, CommLog


class SimWorld:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.route: Optional[Route] = None
        self.supply: Optional[int] = None       # selected input level (V)
        self.manual_supply: Optional[int] = None  # level the "operator" set in manual mode
        self.phase_ok = True
        self.excitation_nominal = 230.0
        self._nominals: Dict[Tuple, float] = {}

    def set_recipe(self, recipe: Recipe) -> None:
        with self.lock:
            self.excitation_nominal = recipe.excitation_nominal() or 230.0
            self._nominals = {}
            for s in build_steps(recipe):
                if s.route:
                    r = s.route
                    self._nominals[(r["kind"], r["a1"], r["a2"], r["b"])] = s.nominal_voltage

    def applied(self) -> float:
        level = self.supply or self.manual_supply
        return float(level) * 0.985 if level else 0.0      # mains a little low, like real life

    def measured(self) -> float:
        with self.lock:
            r = self.route
            if r is None:
                return 0.0
            nominal = self._nominals.get((r.kind, r.a1, r.a2, r.b), 0.0)
            return nominal * self.applied() / self.excitation_nominal


class SimRelayBoard:
    def __init__(self, world: SimWorld, log_: CommLog) -> None:
        self.world = world
        self.log = log_
        self.port = "SIMULATOR"
        self.ident = "DTECT-CTRL v3 (simulated)"
        self.result_indicator: str | None = None
        self.watchdog_tripped = False
        self._connected = False

    @property
    def simulated(self) -> bool:
        return True

    @property
    def connected(self) -> bool:
        return self._connected

    def connect(self, port: str = "", baud: int = 115200) -> bool:
        self._connected = True
        self.result_indicator = None
        self.log.add("sys", "simulator connected")
        return True

    def close(self) -> None:
        self._connected = False

    def _cmd(self, text: str, reply: str) -> str:
        if not self._connected:
            raise BoardError("Controller not connected")
        self.log.add("tx", text)
        self.log.add("rx", reply)
        return reply

    def command(self, cmd: str) -> str:
        return self._cmd(cmd, "OK SIM")

    def ping(self) -> None:
        if not self._connected:
            raise BoardError("Controller not connected")

    def route(self, route: Optional[Route]) -> None:
        if route is None:
            return self.open_all()
        text = f"ROUTE A {route.a1} {route.a2}" if route.kind == "A" else f"ROUTE B {route.b}"
        self._cmd(text, "OK " + text)
        self.world.route = route

    def open_all(self) -> None:
        self._cmd("OPEN", "OK OPEN")
        self.world.route = None

    def supply(self, level: Optional[int]) -> None:
        self._cmd(f"SUPPLY {level or 'OFF'}", f"OK SUPPLY {level or 'OFF'}")
        self.world.supply = level

    def set_result_indicator(self, verdict: str | None) -> None:
        if verdict and (self.world.supply is not None or self.world.route is not None):
            raise BoardError("ERR OUTPUTS_ACTIVE")
        command = f"RESULT {verdict or 'NONE'}"
        self._cmd(command, f"OK {command}")
        self.result_indicator = verdict

    def phase_percent(self) -> Optional[float]:
        # The real detector dips LOW near zero crossings, so "in phase" is mostly, not always, HIGH.
        pct = random.randint(80, 100) if self.world.phase_ok else random.randint(0, 10)
        self._cmd("PHASE", f"OK PHASE {int(pct >= 50)} {pct}")
        return float(pct)

    def status(self) -> str:
        r = self.world.route
        route = "NONE" if r is None else (f"A {r.a1} {r.a2}" if r.kind == "A" else f"B {r.b}")
        return self._cmd("STATUS", f"OK STATUS route={route} supply={self.world.supply or 'OFF'}"
                                  f" result={self.result_indicator or 'NONE'}")


class SimMeter(MeterBase):
    POLL_S = 0.2

    def __init__(self, channel: str, world: SimWorld) -> None:
        super().__init__(channel, f"SIM-{channel.upper()}")
        self.world = world
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    @property
    def simulated(self) -> bool:
        return True

    def start(self) -> None:
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True, name=f"sim-{self.channel}")
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        while not self._stop.is_set():
            v = self.world.applied() if self.channel == "v1" else self.world.measured()
            if v:
                v *= 1 + random.uniform(-0.002, 0.002)
            v = round(v, 3 if v < 10 else 2 if v < 100 else 1)
            self._push(v, "ACV", False, f"{v} V")
            time.sleep(self.POLL_S)

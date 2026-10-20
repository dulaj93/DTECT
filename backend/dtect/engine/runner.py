"""
Test runner — runs one transformer unit at a time.

    idle --prepare--> confirm --confirm--> running --> done (PASS | FAIL | ABORTED | ERROR)
      ^                  |cancel                           | next_unit / retry -> confirm
      +------------------+------------- finish ------------+

STOP (stop/estop) is accepted in any state: relays open and the supply drops at once.

Per step: route the relays, hold for the settle time, average V2 (and V1 at the
same moment), expected = nominal x V1 / excitation nominal, hybrid tolerance,
then the phase input for main windings.
"""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime
from typing import Callable, List, Optional

from dtect.domain.recipe import Recipe
from dtect.domain.routing import Route
from dtect.domain.rules import check_ordering, compute_ratio, evaluate
from dtect.domain.sequence import build_steps, validate_recipe
from dtect.hardware.bench import Bench
from dtect.storage import recipes as recipe_store
from dtect.storage import results as result_store

log = logging.getLogger(__name__)


class RunError(RuntimeError):
    """A request the runner cannot accept in its current state (shown to the operator)."""


class _Abort(Exception):
    pass


class TestRunner:
    def __init__(self, bench: Bench) -> None:
        self.bench = bench
        self._lock = threading.RLock()
        self._abort = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._listeners: List[Callable[[dict], None]] = []
        self._recipe: Optional[Recipe] = None
        self._reset_session()
        self._reset_unit()
        self.state = "idle"

    # ── observers ───────────────────────────────────────────────────────
    def subscribe(self, fn: Callable[[dict], None]) -> None:
        self._listeners.append(fn)

    def _notify(self) -> None:
        snap = self.snapshot()
        for fn in list(self._listeners):
            try:
                fn(snap)
            except Exception:
                log.exception("run listener failed")

    # ── state ───────────────────────────────────────────────────────────
    def _reset_session(self) -> None:
        self.operator = ""
        self.session = {"tested": 0, "passed": 0, "failed": 0}

    def _reset_unit(self) -> None:
        self.serial = ""
        self.steps: List[dict] = []
        self.current = -1
        self.verdict: Optional[str] = None
        self.message = ""
        self.started_at: Optional[str] = None
        self.finished_at: Optional[str] = None
        self.applied_voltage: Optional[float] = None
        self.result_id: Optional[str] = None
        self.notes: List[str] = []

    def snapshot(self) -> dict:
        with self._lock:
            r = self._recipe
            st = self.bench.settings
            return {
                "state": self.state,
                "recipe": None if r is None else {
                    "transformer_id": r.transformer_id, "name": r.name,
                    "supply_level": r.test.supply_level,
                    "energize_winding": r.auto_matrix.energize_winding,
                    "excitation_nominal": r.excitation_nominal(),
                },
                "supply_mode": st.supply.mode,
                "operator": self.operator, "serial": self.serial,
                "steps": self.steps, "current": self.current,
                "verdict": self.verdict, "message": self.message, "notes": self.notes,
                "started_at": self.started_at, "finished_at": self.finished_at,
                "applied_voltage": self.applied_voltage, "result_id": self.result_id,
                "session": dict(self.session),
            }

    # ── commands ────────────────────────────────────────────────────────
    def prepare(self, transformer_id: str, operator: str, serial: str) -> dict:
        with self._lock:
            if self.state == "running":
                raise RunError("A test is already running")
            if not serial.strip():
                raise RunError("Enter the serial number of the unit")
            recipe = recipe_store.load_recipe(transformer_id)
            problems = [i.message for i in validate_recipe(recipe) if i.level == "error"]
            if problems:
                raise RunError("This transformer recipe has errors: " + "; ".join(problems[:3]))
            if self._recipe is None or self._recipe.transformer_id != transformer_id \
                    or operator != self.operator:
                self._reset_session()
            self._recipe = recipe
            self.operator = operator.strip()
            self._reset_unit()
            self.serial = serial.strip()
            phase = self.bench.settings.run.phase_check
            self.steps = [{**s.model_dump(), "status": "pending"}
                          for s in build_steps(recipe, phase_enabled=phase)]
            self.bench.use_recipe(recipe)
            self.state = "confirm"
        self._notify()
        return self.snapshot()

    def confirm(self) -> dict:
        with self._lock:
            if self.state != "confirm":
                raise RunError("Nothing is waiting to start")
            if not self.bench.board or not self.bench.board.connected:
                raise RunError("The relay controller is not connected")
            self._abort.clear()
            self.state = "running"
            self.started_at = datetime.now().isoformat(timespec="seconds")
            self._thread = threading.Thread(target=self._run, daemon=True, name="test-run")
            self._thread.start()
        self._notify()
        return self.snapshot()

    def cancel(self) -> dict:
        with self._lock:
            if self.state == "running":
                raise RunError("Use STOP to stop a running test")
            self.state = "idle" if self.state == "confirm" else self.state
        self._notify()
        return self.snapshot()

    def stop(self, emergency: bool = False) -> dict:
        self._abort.set()
        self.bench.safe_off()
        with self._lock:
            if self.state == "confirm":
                self.state = "idle"
            if emergency:
                self.message = "Emergency stop — all relays opened, supply off"
        if self._thread and self._thread.is_alive() and threading.current_thread() is not self._thread:
            self._thread.join(timeout=5.0)
        self._notify()
        return self.snapshot()

    def next_unit(self, serial: str) -> dict:
        if self._recipe is None:
            raise RunError("Choose a transformer first")
        return self.prepare(self._recipe.transformer_id, self.operator, serial)

    def retry(self) -> dict:
        if self._recipe is None or not self.serial:
            raise RunError("Nothing to retry")
        return self.prepare(self._recipe.transformer_id, self.operator, self.serial)

    def finish(self) -> dict:
        with self._lock:
            if self.state == "running":
                raise RunError("Stop the test first")
            self._recipe = None
            self._reset_session()
            self._reset_unit()
            self.state = "idle"
        self._notify()
        return self.snapshot()

    # ── the test itself (worker thread) ─────────────────────────────────
    def _sleep(self, seconds: float) -> None:
        if self._abort.wait(seconds):
            raise _Abort()

    def _run(self) -> None:
        recipe = self._recipe
        st = self.bench.settings
        v1, v2 = self.bench.meter("v1"), self.bench.meter("v2")
        level = recipe.test.supply_level
        exc_nominal = recipe.excitation_nominal()
        applied_readings = []
        try:
            # 1. input supply + V1 check
            self._set_message(f"Switching input to {level} V…" if st.supply.mode == "auto"
                              else f"Checking input voltage ({level} V)…")
            self.bench.set_supply(level)
            self._sleep(st.run.supply_settle_s if st.supply.mode == "auto" else 0.5)
            applied = v1.wait_average(3, time.time(), timeout=8.0, abort=self._abort.is_set)
            if self._abort.is_set():
                raise _Abort()
            if applied is None:
                raise RunError("V1 meter is not giving a voltage reading — check the meter and its mode (AC V)")
            tol = st.supply.v1_tolerance_percent / 100.0
            if abs(applied - level) > level * tol:
                raise RunError(f"Input voltage is {applied:.1f} V but this test needs {level} V "
                               f"(±{st.supply.v1_tolerance_percent:g} %)")

            # 2. steps
            for i, step in enumerate(self.steps):
                with self._lock:
                    self.current = i
                    step["status"] = "measuring"
                self._set_message(f"Measuring {step['label']}")
                if not step["route"]:
                    raise RunError(f"Step {i + 1} has no relay route: {step['route_error']}")
                self.bench.route(Route(**{k: step["route"][k] for k in ("kind", "a1", "a2", "b")}))
                self._sleep(st.run.settle_s)
                since = time.time()
                measured = v2.wait_average(st.run.samples, since, timeout=10.0, abort=self._abort.is_set)
                applied = v1.wait_average(2, since, timeout=5.0, abort=self._abort.is_set)
                if self._abort.is_set():
                    raise _Abort()
                if measured is None or applied is None:
                    raise RunError(f"No reading from the {'V2' if measured is None else 'V1'} meter")
                applied_readings.append(applied)
                ratio = compute_ratio(applied, step["excitation_nominal"] or exc_nominal)
                v = evaluate(measured, step["nominal_voltage"] * ratio,
                             step["tolerance_percent"], step["minimum_absolute_delta"])
                phase = self.bench.phase() if step["phase_check"] else None
                passed = v.passed and phase is not False
                with self._lock:
                    step.update(status="pass" if passed else "fail", measured=round(measured, 4),
                                applied=round(applied, 3), expected=round(v.expected, 4),
                                deviation=round(v.deviation, 4),
                                deviation_percent=None if v.deviation_percent == float("inf")
                                else round(v.deviation_percent, 2),
                                window=round(v.window, 4), phase=phase, passed=passed)
                self._notify()
            self.bench.open_all()

            # 3. verdict
            critical_fail = any(not s["passed"] for s in self.steps if s["critical"])
            ok_order, problems = check_ordering(
                {s["nominal_voltage"]: s["measured"] for s in self.steps
                 if s["tap_index"] is None and not s["energizing_tap"]})
            notes = problems if not ok_order else []
            self._finish("FAIL" if critical_fail else "PASS",
                         "Unit passed" if not critical_fail else
                         f"{sum(not s['passed'] for s in self.steps)} step(s) failed", notes)
        except _Abort:
            self._finish("ABORTED", self.message if "Emergency" in self.message else "Test stopped by operator")
        except Exception as exc:
            log.exception("Test run failed")
            self._finish("ERROR", str(exc))
        finally:
            if applied_readings:
                self.applied_voltage = round(sum(applied_readings) / len(applied_readings), 2)
            self.bench.safe_off()
            if self.verdict in ("PASS", "FAIL"):
                self._save()
            self._notify()

    def _set_message(self, text: str) -> None:
        with self._lock:
            self.message = text
        self._notify()

    def _finish(self, verdict: str, message: str, notes: Optional[List[str]] = None) -> None:
        with self._lock:
            for s in self.steps:
                if s["status"] in ("pending", "measuring"):
                    s["status"] = "skipped"
            self.verdict, self.message = verdict, message
            self.notes = notes or []
            self.finished_at = datetime.now().isoformat(timespec="seconds")
            self.state = "done"
            if verdict in ("PASS", "FAIL"):
                self.session["tested"] += 1
                self.session["passed" if verdict == "PASS" else "failed"] += 1

    def _save(self) -> None:
        r = self._recipe
        result = {
            "station": self.bench.settings.station_name,
            "transformer_id": r.transformer_id, "transformer_name": r.name,
            "serial": self.serial, "operator": self.operator,
            "started_at": self.started_at, "finished_at": self.finished_at,
            "verdict": self.verdict, "message": self.message, "notes": self.notes,
            "supply_level": r.test.supply_level, "applied_voltage": self.applied_voltage,
            "excitation_nominal": r.excitation_nominal(),
            "passed_steps": sum(1 for s in self.steps if s.get("passed")),
            "total_steps": len(self.steps),
            "simulated": self.bench.simulated,
            "steps": [{**s, "phase": {True: "IN", False: "OUT", None: ""}[s.get("phase")]}
                      for s in self.steps],
            "recipe": r.to_json(),
        }
        try:
            self.result_id = result_store.save_result(result)
        except Exception as exc:
            log.exception("Saving the result failed")
            self.notes.append(f"Result could not be saved: {exc}")

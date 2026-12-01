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
from dtect.hardware.meters import MeterBase, StableReading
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
            self._check_input(v1, level)

            # 2. steps — every result is confirmed by repeated, independent measurements:
            #    PASS needs pass_confirmations passing checks, FAIL needs fail_confirmations
            #    failing checks; each re-check re-makes the route and reads fresh values.
            need_pass = max(2, st.run.pass_confirmations)   # policy: never fewer than 2 / 3
            need_fail = max(3, st.run.fail_confirmations)
            for i, step in enumerate(self.steps):
                with self._lock:
                    self.current = i
                    step["status"] = "measuring"
                if not step["route"]:
                    raise RunError(f"Step {i + 1} has no relay route: {step['route_error']}")
                route = Route(**{k: step["route"][k] for k in ("kind", "a1", "a2", "b")})
                attempts: List[dict] = []
                passes = fails = 0
                while passes < need_pass and fails < need_fail:
                    n = len(attempts) + 1
                    if n == 1:
                        self._set_message(f"Measuring {step['label']}")
                    elif fails:
                        self._set_message(f"Re-checking {step['label']} (check {n}: "
                                          f"{fails} fail{'s' if fails > 1 else ''} so far)")
                    else:
                        self._set_message(f"Confirming {step['label']} (check {n})")
                    if n > 1:
                        self.bench.open_all()          # re-make the contacts for an independent check
                        self._sleep(0.3)
                    self.bench.route(route)
                    self._sleep(st.run.settle_s)
                    a = self._measure(step, v1, v2, exc_nominal)
                    attempts.append(a)
                    if a["passed"]:
                        passes += 1
                    else:
                        fails += 1
                    with self._lock:      # show the latest check live
                        step.update({k: a[k] for k in self._SHOWN}, checks=f"{passes}✓ {fails}✗")
                    self._notify()
                if all(a["measured"] is None for a in attempts):
                    raise RunError(f"No reading from the V2 meter on {step['label']} — check the meter")

                passed = passes >= need_pass
                same = [a for a in attempts if a["passed"] == passed]
                rep = ([a for a in same if a["measured"] is not None] or same)[-1]   # reported check
                errors = [rep["error"]] if rep["error"] else []
                if passes and fails:
                    errors.append(f"inconsistent checks: {passes} pass / {fails} fail — "
                                  f"check the connections")
                if rep["applied"] is not None:
                    applied_readings.append(rep["applied"])
                with self._lock:
                    step.update({k: rep[k] for k in self._SHOWN},
                                status="pass" if passed else "fail", passed=passed,
                                error="; ".join(errors) or None, attempts=attempts,
                                checks=f"{passes}✓ {fails}✗")
                self._notify()
            self.bench.open_all()

            # 3. verdict
            critical_fail = any(not s["passed"] for s in self.steps if s["critical"])
            ok_order, problems = check_ordering(
                {s["nominal_voltage"]: s["measured"] for s in self.steps
                 if s["tap_index"] is None and not s["energizing_tap"] and s.get("measured") is not None})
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

    # step fields copied from the chosen check
    _SHOWN = ("measured", "applied", "expected", "deviation", "deviation_percent", "window",
              "phase", "phase_percent", "spread", "error")

    def _check_input(self, v1: MeterBase, level: int) -> None:
        """V1 must read within tolerance of `level` on pass_confirmations separate checks;
        the run stops only after fail_confirmations bad checks."""
        rs, sup = self.bench.settings.run, self.bench.settings.supply
        need_ok, need_bad = max(2, rs.pass_confirmations), max(3, rs.fail_confirmations)
        ok = bad = 0
        reason = ""
        while ok < need_ok and bad < need_bad:
            if ok + bad:
                self._set_message(f"Checking input voltage ({level} V) again — check {ok + bad + 1}")
                self._sleep(1.0)
            r = self._stable(v1, 3, time.time())
            if r.value is None:
                reason = "V1 meter is not giving a voltage reading — check the meter and its mode (AC V)"
            elif not r.stable:
                reason = f"Input voltage (V1) is not steady — readings vary by {r.spread:.2f} V"
            elif abs(r.value - level) > level * sup.v1_tolerance_percent / 100.0:
                reason = (f"Input voltage is {r.value:.1f} V but this test needs {level} V "
                          f"(±{sup.v1_tolerance_percent:g} %)")
            else:
                ok += 1
                continue
            bad += 1
        if ok < need_ok:
            raise RunError(f"{reason} (confirmed on {bad} checks)")

    def _measure(self, step: dict, v1: MeterBase, v2: MeterBase, exc_nominal: float) -> dict:
        """One independent check of a step (route already closed and settled)."""
        rs = self.bench.settings.run
        since = time.time()
        r2 = self._stable(v2, rs.samples, since)
        ra = self._stable(v1, 3, since)
        ph = self.bench.phase_reading() if step["phase_check"] else None
        phase = ph["in_phase"] if ph else None
        errors = []
        if r2.value is None or ra.value is None:
            errors.append(f"no reading from the {'V2' if r2.value is None else 'V1'} meter")
        else:
            if not r2.stable:
                errors.append(f"V2 reading not stable (spread {r2.spread:.3f} V)")
            if not ra.stable:
                errors.append(f"V1 reading not stable (spread {ra.spread:.2f} V)")
        if ph and phase is None:
            errors.append("no phase reading")
        a = {k: None for k in self._SHOWN}
        a.update(measured=None if r2.value is None else round(r2.value, 4),
                 applied=None if ra.value is None else round(ra.value, 3),
                 phase=phase, phase_percent=ph["percent"] if ph else None,
                 spread=None if r2.spread is None else round(r2.spread, 4))
        passed = False
        if r2.value is not None and ra.value is not None:
            ratio = compute_ratio(ra.value, step["excitation_nominal"] or exc_nominal)
            v = evaluate(r2.value, step["nominal_voltage"] * ratio,
                         step["tolerance_percent"], step["minimum_absolute_delta"])
            a.update(expected=round(v.expected, 4), deviation=round(v.deviation, 4),
                     deviation_percent=None if v.deviation_percent == float("inf")
                     else round(v.deviation_percent, 2), window=round(v.window, 4))
            passed = v.passed and phase is not False and not errors
            if not v.passed:
                errors.append(f"out of tolerance ({v.deviation_percent:+.1f} %)"
                              if v.deviation_percent != float("inf") else "out of tolerance")
            if phase is False:
                errors.append(f"phase OUT ({ph['percent']:.0f} % HIGH)")
        a.update(passed=passed, error="; ".join(errors) or None, t=round(time.time(), 2))
        return a

    def _stable(self, meter: MeterBase, n: int, since: float) -> StableReading:
        """Wait for n agreeing readings (see MeterBase.wait_stable); raises _Abort on STOP."""
        rs = self.bench.settings.run
        r = meter.wait_stable(n, since, rs.stable_tolerance_percent, rs.stable_min_delta_v,
                              timeout=rs.stable_timeout_s, abort=self._abort.is_set)
        if self._abort.is_set():
            raise _Abort()
        return r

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

"""
Test runner — runs one transformer unit at a time.

    idle --prepare--> confirm --confirm--> running --> done (PASS | FAIL | ABORTED | ERROR)
      ^                  |cancel                           | next_unit / retry -> confirm
      +------------------+------------- finish ------------+

STOP (stop/estop) is accepted in any state: relays open and the supply drops at once.

Per step: route the relays, hold for the settle time, then collect V1, V2 and
phase (for main windings) together. Expected = nominal x V1 / excitation nominal.
"""
from __future__ import annotations

import copy
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime
from typing import Callable, List, Optional
from uuid import uuid4

from dtect.domain.recipe import Recipe
from dtect.domain.routing import Route
from dtect.domain.rules import check_ordering, compute_ratio, evaluate
from dtect.domain.sequence import build_steps, validate_recipe
from dtect.hardware.bench import Bench
from dtect.hardware.meters import MeterBase, StableReading
from dtect.hardware.relay_board import BoardError
from dtect.storage import workflow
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
        self._hardware_lock = threading.Lock()
        self._closing = False
        self.revision: int | None = None
        self._scan_ids: set[str] = set()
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
        self.order_ref: str | None = None
        self.order_id: str | None = None
        self.scan_permit: str | None = None
        self._pause_after_run = False
        self._scan_ids.clear()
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
                    "transformer_id": r.transformer_id, "name": r.name, "revision": self.revision,
                    "supply_level": r.test.supply_level,
                    "energize_winding": r.auto_matrix.energize_winding,
                    "excitation_nominal": r.excitation_nominal(),
                },
                "supply_mode": st.supply.mode,
                "operator": self.operator, "serial": self.serial,
                "order_ref": self.order_ref, "order_id": self.order_id,
                "scan_permit": self.scan_permit, "simulated": self.bench.simulated,
                "steps": copy.deepcopy(self.steps), "current": self.current,
                "verdict": self.verdict, "message": self.message, "notes": self.notes,
                "started_at": self.started_at, "finished_at": self.finished_at,
                "applied_voltage": self.applied_voltage, "result_id": self.result_id,
                "session": dict(self.session),
            }

    # ── commands ────────────────────────────────────────────────────────
    @property
    def recipe(self) -> Recipe | None:
        return self._recipe

    @staticmethod
    def visible(snapshot: dict, operator: str) -> dict:
        if snapshot["operator"] in ("", operator):
            return snapshot
        busy = snapshot["state"] in ("confirm", "running") or bool(snapshot["scan_permit"])
        return {**snapshot, "state": "running" if busy else "idle", "recipe": None,
                "operator": "", "serial": "", "steps": [], "current": -1,
                "order_ref": None, "order_id": None, "scan_permit": None,
                "verdict": None, "message": "Station in use" if busy else "", "notes": [],
                "started_at": None, "finished_at": None, "applied_voltage": None,
                "result_id": None, "session": {"tested": 0, "passed": 0, "failed": 0}}

    def snapshot_for(self, operator: str) -> dict:
        return self.visible(self.snapshot(), operator)

    @contextmanager
    def control(self, operator: str, *, new_session: bool = False):
        with self._lock:
            if self.operator not in ("", operator):
                if not new_session or self.state in ("confirm", "running") or self.scan_permit:
                    raise RunError("The station is in use by another operator")
            yield

    @contextmanager
    def station_idle(self):
        with self._lock:
            if self._closing:
                raise RunError("The station is shutting down")
            if self.state in ("confirm", "running") or self.scan_permit:
                raise RunError("Finish or cancel the production run first")
            yield

    @contextmanager
    def shutdown(self):
        with self.station_idle():
            self._closing = True
            try:
                yield
            except Exception:
                self._closing = False
                raise

    @staticmethod
    def _approved_recipe(transformer_id: str, revision: int) -> Recipe:
        row = workflow.design(transformer_id, revision=revision, approved=True)
        if row is None:
            raise RunError("Select a currently approved design revision")
        recipe = Recipe.model_validate_json(row["payload"])
        problems = [issue.message for issue in validate_recipe(recipe) if issue.level == "error"]
        if problems:
            raise RunError("This transformer design has errors: " + ", ".join(problems[:3]))
        return recipe

    def open_order(self, transformer_id: str, revision: int, operator: str, order_ref: str) -> dict:
        if self._closing or self.state in ("confirm", "running"):
            raise RunError("The station is busy")
        order_ref = result_store.order_reference(order_ref)
        recipe = self._approved_recipe(transformer_id, revision)
        if self.order_ref is not None:
            self._show_result_indicator(None)
        self._reset_session()
        self._reset_unit()
        self._recipe, self.revision, self.operator = recipe, revision, operator
        self.order_ref, self.order_id = order_ref, str(uuid4())
        self.state = "idle"
        self._notify()
        return self.snapshot()

    def _check_order(self, order_id: str) -> None:
        if self.order_id != order_id or self._recipe is None:
            raise RunError("Open the order again before scanning")
        if self._closing or self.state not in ("idle", "done"):
            raise RunError("Wait for the current test to finish")

    def arm_scan(self, order_id: str) -> dict:
        self._check_order(order_id)
        self._approved_recipe(self._recipe.transformer_id, self.revision)
        self._check_ready()
        self.scan_permit = str(uuid4())
        self._notify()
        return self.snapshot()

    def scan_unit(self, order_id: str, serial: str, scan_id: str, permit: str | None, retry: bool) -> dict:
        if self.order_id == order_id and scan_id in self._scan_ids:
            return self.snapshot()
        self._check_order(order_id)
        if not self.bench.simulated and (not self.scan_permit or self.scan_permit != permit):
            raise RunError("Confirm the bench setup before scanning the unit")
        if retry and (self.state != "done" or serial.strip() != self.serial):
            raise RunError("Choose the completed serial number to retest")
        if self.state == "done" and not self.result_id and not retry:
            raise RunError("The last result could not be saved. Use Retest for that serial.")
        try:
            return self.prepare(self._recipe.transformer_id, self.operator, serial, self.revision,
                                scan_id=scan_id, retry=retry, start_on_scan=True)
        except Exception:
            self._scan_ids.discard(scan_id)
            if self.state == "confirm":
                self.state = "idle"
            self._notify()
            raise

    def prepare(self, transformer_id: str, operator: str, serial: str, revision: int,
                *, scan_id: str | None = None, retry: bool = False, start_on_scan: bool = False,
                order_ref: str | None = None) -> dict:
        with self._lock:
            if self._closing:
                raise RunError("The station is shutting down")
            order_ref = result_store.order_reference(order_ref) if order_ref is not None else self.order_ref
            if order_ref is None:
                raise RunError("Open an order before starting a test")
            if scan_id and operator == self.operator and order_ref == self.order_ref and scan_id in self._scan_ids:
                return self.snapshot()
            if self.state in ("confirm", "running"):
                raise RunError("A test is already pending or running")
            serial = serial.strip()
            if not serial or any(not ch.isprintable() for ch in serial):
                raise RunError("Enter a valid serial number")
            same_session = self._recipe and self._recipe.transformer_id == transformer_id \
                and self.revision == revision and self.operator == operator and self.order_ref == order_ref
            if same_session and serial == self.serial and not retry and self.result_id:
                raise RunError("Use Retest to test this serial again")
            recipe = self._approved_recipe(transformer_id, revision)
            if self.bench.simulated or start_on_scan:
                self._check_ready()
            if not same_session:
                self._reset_session()
            self._recipe, self.revision, self.operator = recipe, revision, operator
            self.order_ref = order_ref
            self._reset_unit()
            self.serial = serial
            self.steps = [{**step.model_dump(), "status": "pending"} for step in
                          build_steps(recipe, phase_enabled=self.bench.settings.run.phase_check)]
            self.bench.use_recipe(recipe)
            if scan_id:
                self._scan_ids.add(scan_id)
            self.state = "confirm"
            if start_on_scan or (self.bench.simulated and scan_id):
                return self.confirm()
        self._notify()
        return self.snapshot()

    def _check_ready(self) -> None:
        if not self.bench.board or not self.bench.board.connected:
            raise RunError("The relay controller is not connected")
        if self.bench.shutdown_failed:
            raise RunError("Shutdown commands were not confirmed. Check the station and press STOP before starting.")
        if self.bench.route_now is not None or self.bench.supply_now is not None:
            raise RunError("Turn off the manual outputs before starting a production test")

    def confirm(self) -> dict:
        with self._lock:
            if self.state != "confirm":
                raise RunError("Nothing is waiting to start")
            self._check_ready()
            if workflow.design(self._recipe.transformer_id, revision=self.revision, approved=True) is None:
                self.state = "idle"
                self._notify()
                raise RunError("The approval changed. Select the current design revision.")
            self.bench.set_result_indicator(None)
            self.scan_permit = None
            self._pause_after_run = False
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
            self.scan_permit = None
            self.state = "idle" if self.state == "confirm" else self.state
        self._notify()
        return self.snapshot()

    def sign_out(self, operator: str) -> None:
        with self._lock:
            if self.operator != operator:
                return
            if self.state == "running":
                self._pause_after_run = True
            else:
                self.cancel()

    def stop(self, emergency: bool = False, *, disclose: bool = True) -> dict:
        with self._lock:
            self._abort.set()
            self.scan_permit = None
            if self.state == "confirm":
                self.state = "idle"
            if emergency:
                self.message = "Emergency stop requested"
            worker = self._thread
            with self._hardware_lock:
                outputs_off = self.bench.safe_off()
        if worker and worker.is_alive() and threading.current_thread() is not worker:
            worker.join(timeout=5.0)
        self._notify()
        if emergency and not outputs_off:
            raise RunError("Shutdown commands were not confirmed. Check the station locally.")
        return self.snapshot() if disclose else {"ok": True}

    def next_unit(self, serial: str, scan_id: str | None = None) -> dict:
        if scan_id and scan_id in self._scan_ids:
            return self.snapshot()
        if self.state != "done" or not self.result_id:
            raise RunError("Wait for the current result to be saved")
        return self.prepare(self._recipe.transformer_id, self.operator, serial, self.revision, scan_id=scan_id)

    def retry(self) -> dict:
        if self.state != "done" or not self.serial:
            raise RunError("There is no completed test to retry")
        return self.prepare(self._recipe.transformer_id, self.operator, self.serial, self.revision, retry=True)

    def finish(self) -> dict:
        with self._lock:
            if self.state == "running":
                raise RunError("Stop the test first")
            self._show_result_indicator(None)
            self._recipe = None
            self._reset_session()
            self._reset_unit()
            self.state = "idle"
        self._notify()
        return self.snapshot()

    def _show_result_indicator(self, verdict: str | None) -> bool:
        try:
            self.bench.set_result_indicator(verdict)
        except BoardError as exc:
            log.warning("Could not update result indicator: %s", exc)
            return False
        return True

    # ── the test itself (worker thread) ─────────────────────────────────
    def _sleep(self, seconds: float) -> None:
        if self._abort.wait(seconds):
            raise _Abort()

    def _switch_output(self, action, value) -> None:
        with self._hardware_lock:
            if self._abort.is_set():
                raise _Abort()
            action(value)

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
            self._switch_output(self.bench.set_supply, level)
            self._sleep(st.run.supply_settle_s if st.supply.mode == "auto" else 0.5)
            self._check_input(v1, level)

            # 2. Each step uses one route and settles once. Every confirmation
            #    reads fresh voltage and phase samples on that route.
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
                    if n == 1:
                        self._switch_output(self.bench.route, route)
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
            self._sleep(0)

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
            with self._hardware_lock:
                outputs_off = self.bench.safe_off()
            with self._lock:
                if not outputs_off:
                    self._finish("ERROR", "Shutdown commands were not confirmed. Check the station locally.")
                elif self._abort.is_set() and self.verdict in ("PASS", "FAIL"):
                    self._finish("ABORTED", "Test stopped by operator")
                self._save()
                if self.result_id is None:
                    self.verdict, self.message = "ERROR", "Test result could not be saved"
                if self.verdict in ("PASS", "FAIL"):
                    self.session["tested"] += 1
                    self.session["passed" if self.verdict == "PASS" else "failed"] += 1
                    if not self._show_result_indicator(self.verdict):
                        self.notes.append("The controller did not confirm the result indicator.")
                    if self.order_id and not self._pause_after_run:
                        self.scan_permit = str(uuid4())
                self.state = "done"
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
        """Collect fresh voltage and phase samples concurrently on the settled route."""
        rs = self.bench.settings.run
        since = time.time()
        cancel_voltages = threading.Event()
        with ThreadPoolExecutor(max_workers=2, thread_name_prefix="test-voltage") as workers:
            v2_reading = workers.submit(self._stable, v2, rs.samples, since, cancel_voltages)
            v1_reading = workers.submit(self._stable, v1, 3, since, cancel_voltages)
            try:
                ph = (self.bench.phase_reading(abort=self._abort.is_set)
                      if step["phase_check"] else None)
                self._sleep(0)
                r2, ra = v2_reading.result(), v1_reading.result()
            finally:
                cancel_voltages.set()
        self._sleep(0)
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

    def _stable(self, meter: MeterBase, n: int, since: float,
                cancel: threading.Event | None = None) -> StableReading:
        """Wait for n agreeing readings (see MeterBase.wait_stable); raises _Abort on STOP."""
        rs = self.bench.settings.run
        r = meter.wait_stable(n, since, rs.stable_tolerance_percent, rs.stable_min_delta_v,
                              timeout=rs.stable_timeout_s,
                              abort=lambda: self._abort.is_set() or (cancel is not None and cancel.is_set()))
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

    def _save(self) -> None:
        r = self._recipe
        result = {
            "station": self.bench.settings.station_name,
            "transformer_id": r.transformer_id, "transformer_name": r.name,
            "serial": self.serial, "operator": self.operator, "revision": self.revision,
            "order_ref": self.order_ref,
            "started_at": self.started_at, "finished_at": self.finished_at,
            "verdict": self.verdict, "message": self.message, "notes": self.notes,
            "supply_level": r.test.supply_level, "applied_voltage": self.applied_voltage,
            "excitation_nominal": r.excitation_nominal(),
            "passed_steps": sum(1 for s in self.steps if s.get("passed")),
            "total_steps": len(self.steps),
            "simulated": self.bench.simulated,
            "measurement_settings": self.bench.settings.run.model_dump(),
            "steps": [{**s, "phase": {True: "IN", False: "OUT", None: ""}[s.get("phase")]}
                      for s in self.steps],
            "recipe": r.to_json(),
        }
        try:
            self.result_id = result_store.save_result(result)
        except Exception as exc:
            log.exception("Saving the result failed")
            self.notes.append(f"Result could not be saved: {exc}")

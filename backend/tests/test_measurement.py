"""Steady-reading detection (meters) and averaged phase detection (bench)."""
import time
from threading import Barrier

from dtect.config import Settings
from dtect.engine.runner import TestRunner as Runner
from dtect.hardware.bench import Bench
from dtect.hardware.meters import MeterBase, StableReading


def _meter_with(values, since):
    m = MeterBase("v2")
    with m._lock:
        for i, v in enumerate(values):
            m._samples.append((since + 0.01 * (i + 1), v))
    return m


def test_wait_stable_skips_settling_transient():
    since = time.time()
    # old value, auto-ranging garbage, then the real 24 V reading
    m = _meter_with([230.0, 0.0, 31.7, 24.05, 24.02, 24.04, 24.03, 24.05], since)
    r = m.wait_stable(5, since, tol_percent=1.0, tol_abs=0.02, timeout=0.2)
    assert r.stable
    assert abs(r.value - 24.038) < 0.001


def test_wait_stable_reports_unsteady_reading():
    since = time.time()
    m = _meter_with([10.0, 12.0, 9.0, 11.5, 8.0, 12.5], since)
    r = m.wait_stable(5, since, tol_percent=1.0, tol_abs=0.02, timeout=0.2)
    assert not r.stable
    assert r.value is not None and r.spread > 3.0


def test_wait_stable_low_reading_uses_absolute_band():
    since = time.time()
    m = _meter_with([0.011, 0.020, 0.015, 0.009, 0.018], since)
    assert m.wait_stable(5, since, tol_percent=1.0, tol_abs=0.02, timeout=0.2).stable


def test_wait_stable_too_few_readings():
    since = time.time()
    r = _meter_with([5.0, 5.0], since).wait_stable(5, since, 1.0, 0.02, timeout=0.2)
    assert r.value is None and not r.stable


class _Board:
    connected = True

    def __init__(self, percents):
        self._p = list(percents)

    def phase_percent(self):
        return self._p.pop(0)


def _bench(percents, samples=5, threshold=50.0):
    s = Settings()
    s.run.phase_samples, s.run.phase_threshold_percent = samples, threshold
    b = Bench(s)
    b.board = _Board(percents)
    return b


def test_phase_average_tolerates_low_dips():
    # in phase, but two windows caught mostly LOW (dips near zero crossings)
    r = _bench([95, 20, 90, 35, 100]).phase_reading()
    assert r["in_phase"] is True and r["percent"] == 68.0


def test_phase_out_when_mostly_low():
    assert _bench([5, 0, 60, 10, 0]).phase_reading()["in_phase"] is False


def test_phase_no_answer():
    r = _bench([None, None], samples=2).phase_reading()
    assert r["in_phase"] is None and r["readings"] == []


def test_phase_sampling_stops_between_windows():
    bench = _bench([95, 90], samples=2)
    result = bench.phase_reading(abort=lambda: len(bench.board._p) == 1)
    assert result["in_phase"] is None
    assert bench.board._p == [90]


def test_measurement_collects_voltage_and_phase_together(monkeypatch):
    bench = _bench([95], samples=1)
    runner = Runner(bench)
    collecting = Barrier(3, timeout=2)
    starts = {}

    class Meter(MeterBase):
        def wait_stable(self, n, since, *args, **kwargs):
            starts[self.channel] = (n, since)
            collecting.wait()
            return StableReading(230.0 if self.channel == "v1" else 24.0, True, 0.0, n)

    def phase_percent():
        collecting.wait()
        return 95

    monkeypatch.setattr(bench.board, "phase_percent", phase_percent)
    step = {"phase_check": True, "excitation_nominal": 230, "nominal_voltage": 24,
            "tolerance_percent": 1, "minimum_absolute_delta": 0.02}
    result = runner._measure(step, Meter("v1"), Meter("v2"), 230)

    assert starts["v1"][0] == 3
    assert starts["v2"][0] == bench.settings.run.samples
    assert starts["v1"][1] == starts["v2"][1]
    assert result["passed"] and result["measured"] == 24.0 and result["phase_percent"] == 95

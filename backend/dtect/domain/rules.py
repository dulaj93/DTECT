"""
Ratio maths and pass/fail evaluation (unchanged from v4's ratio_engine).

Production testing applies a reduced or nominal voltage to the energizing
winding; every other winding scales by the same factor:

    ratio    = applied_voltage / excitation_nominal
    expected = measurement_nominal * ratio

Hybrid tolerance keeps small adjacent voltages distinguishable:

    window = max(expected * tolerance% , minimum_absolute_delta)
    PASS  <=> |measured - expected| <= window
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Tuple


def compute_ratio(applied_voltage: float, excitation_nominal: float) -> float:
    if excitation_nominal == 0:
        raise ValueError("Excitation nominal voltage cannot be zero")
    return applied_voltage / excitation_nominal


def compute_expected(nominal_output: float, ratio: float) -> float:
    return nominal_output * ratio


@dataclass(frozen=True)
class Verdict:
    passed: bool
    expected: float
    measured: float
    deviation: float          # |measured - expected| (V)
    deviation_percent: float  # relative to expected (inf when expected is 0)
    window: float             # allowed deviation (V)


def evaluate(measured: float, expected: float, tolerance_percent: float,
             minimum_absolute_delta: float = 0.1) -> Verdict:
    deviation = abs(measured - expected)
    window = max(abs(expected) * tolerance_percent / 100.0, minimum_absolute_delta)
    dev_pct = (deviation / abs(expected) * 100.0) if expected else float("inf")
    return Verdict(deviation <= window, expected, measured, deviation, dev_pct, window)


def check_ordering(nominal_to_measured: Dict[float, float]) -> Tuple[bool, List[str]]:
    """Measured voltages must keep the nominal order (11 V winding < 13 V winding …)."""
    items = sorted(nominal_to_measured.items())
    problems = []
    for (nom_lo, meas_lo), (nom_hi, meas_hi) in zip(items, items[1:]):
        if nom_lo != nom_hi and meas_lo >= meas_hi:
            problems.append(f"{nom_lo:g} V winding measured {meas_lo:.3f} V, "
                            f"not below {nom_hi:g} V winding ({meas_hi:.3f} V)")
    return not problems, problems

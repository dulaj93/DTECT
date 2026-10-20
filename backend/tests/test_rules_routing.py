import math

import pytest

from dtect.domain.routing import Route, RoutingError, route_a, route_b
from dtect.domain.rules import check_ordering, compute_expected, compute_ratio, evaluate


def test_ratio_scales_expected_voltage():
    ratio = compute_ratio(115, 230)
    assert ratio == 0.5
    assert compute_expected(24, ratio) == 12


def test_ratio_rejects_zero_nominal():
    with pytest.raises(ValueError):
        compute_ratio(230, 0)


def test_percentage_window():
    v = evaluate(measured=117, expected=115, tolerance_percent=5)
    assert v.passed and math.isclose(v.window, 5.75)
    assert not evaluate(measured=122, expected=115, tolerance_percent=5).passed


def test_absolute_floor_for_small_voltages():
    # 5 % of 1 V is 0.05 V, but the 0.1 V floor applies
    assert evaluate(measured=1.09, expected=1.0, tolerance_percent=5, minimum_absolute_delta=0.1).passed
    assert not evaluate(measured=1.2, expected=1.0, tolerance_percent=5, minimum_absolute_delta=0.1).passed


def test_ordering_check_flags_inversion():
    ok, problems = check_ordering({11: 11.2, 13: 10.9})
    assert not ok and len(problems) == 1
    assert check_ordering({11: 11.0, 13: 13.1})[0]


def test_route_a_relays_and_order():
    r = route_a(20, 3, "x")             # given in either order
    assert (r.a1, r.a2) == (3, 20)
    assert r.relays == [3, 20, 33, 34]


@pytest.mark.parametrize("a1,a2", [(17, 18), (3, 4), (None, 18), (3, 33)])
def test_route_a_rejects_bad_relays(a1, a2):
    with pytest.raises(RoutingError):
        route_a(a1, a2, "x")


def test_route_b():
    assert route_b(38, "x").relays == [38, 35, 36]
    with pytest.raises(RoutingError):
        route_b(20, "x")
    assert Route("B", b=37).to_json()["kind"] == "B"

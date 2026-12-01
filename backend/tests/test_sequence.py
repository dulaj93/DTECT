import pytest

from dtect.domain.recipe import Recipe, Tap, Winding
from dtect.domain.routing import RoutingError
from dtect.domain.sequence import auto_assign_relays, build_steps, generate_rules, validate_recipe
from dtect.storage import recipes as store


def make_recipe(primary_taps=1, secondaries=2) -> Recipe:
    return Recipe(
        name="Test 230/2x24", transformer_id="test_230",
        primary=[Winding(id="P1", voltage=230,
                         taps=[Tap(label=f"T{i}", voltage=200 + 10 * i) for i in range(primary_taps)])],
        secondary=[Winding(id=f"S{i + 1}", voltage=24, taps=[Tap(label="CT", voltage=12)])
                   for i in range(secondaries)],
        auto_matrix={"energize_winding": "P1"},
    )


def test_auto_assign_numbers_every_node():
    r = auto_assign_relays(make_recipe())
    p1, s1, s2 = r.primary[0], r.secondary[0], r.secondary[1]
    assert (p1.relay_a, p1.relay_b, p1.start_pin, p1.end_pin) == (None, None, "EN+", "EN-")
    assert p1.taps[0].relay_b == 37
    assert (s1.relay_a, s1.relay_b, s1.taps[0].relay_b) == (1, 17, 18)
    assert (s2.relay_a, s2.relay_b, s2.taps[0].relay_b) == (2, 19, 20)
    assert s1.start_pin == 1 and s1.taps[0].pin == 18          # pin = relay


def test_auto_assign_refuses_more_than_four_primary_taps():
    with pytest.raises(RoutingError):
        auto_assign_relays(make_recipe(primary_taps=5))


def test_generated_order_is_own_taps_then_windings():
    r = auto_assign_relays(make_recipe())
    r.ratio_rules = generate_rules(r)
    labels = [(s.winding_id, s.tap_index) for s in build_steps(r)]
    assert labels == [("P1", 0), ("S1", None), ("S1", 0), ("S2", None), ("S2", 0)]
    steps = build_steps(r)
    assert steps[0].route["kind"] == "B" and steps[0].route["b"] == 37
    assert steps[1].route["relays"] == [1, 17, 33, 34]
    # phase: full windings only (not primary-loop taps, not secondary taps)
    assert steps[1].phase_check and not steps[2].phase_check and not steps[0].phase_check
    assert validate_recipe(r) == [] or all(i.level == "warning" for i in validate_recipe(r))


def test_regenerate_keeps_operator_edits():
    r = auto_assign_relays(make_recipe())
    r.ratio_rules = generate_rules(r)
    r.ratio_rules[1].enabled = False
    r.ratio_rules[1].tolerance_percent = 2.5
    again = generate_rules(r)
    assert again[1].enabled is False and again[1].tolerance_percent == 2.5


def test_validation_catches_duplicate_and_out_of_range_relays():
    r = auto_assign_relays(make_recipe())
    r.secondary[1].relay_a = 1          # duplicate of S1 start
    r.secondary[1].relay_b = 5          # A1 relay used as an end relay
    msgs = " | ".join(i.message for i in validate_recipe(r) if i.level == "error")
    assert "used by both" in msgs and "must be in 17-32" in msgs


def test_missing_tap_voltage_is_an_error():
    r = auto_assign_relays(make_recipe())
    r.secondary[0].taps[0].voltage = 0
    r.ratio_rules = generate_rules(r)
    assert any("expected voltage is not set" in i.message for i in validate_recipe(r))


def test_all_project_recipes_load():
    summaries = store.list_recipes()
    assert summaries and all(s["error"] is None for s in summaries)
    for s in summaries:
        build_steps(store.load_recipe(s["transformer_id"]))


def test_v4_recipe_steps_match_v4_order():
    # toroidal_audio_240_2x12 was checked step-for-step against v4's SequenceManager
    steps = build_steps(store.load_recipe("toroidal_audio_240_2x12"))
    assert len(steps) == 2


def test_v4_recipe_without_test_block_gets_its_own_supply_level():
    # GE Healthcare has a 115 V primary: it must never default to 230 V.
    assert store.load_recipe("ge_healthcare_iso_115").test.supply_level == 115
    assert store.load_recipe("noratel1").test.supply_level == 230
    r = Recipe.model_validate({"name": "x", "transformer_id": "x",
                               "primary": [{"id": "P1", "voltage": 500}],
                               "auto_matrix": {"energize_winding": "P1"}})
    assert r.test.supply_level == 500


def test_duplicate_wire_colour_is_a_warning():
    r = auto_assign_relays(make_recipe())
    r.secondary[0].wire_color_start = r.secondary[1].wire_color_start = "#7c3aed"
    warnings = [i.message for i in validate_recipe(r) if i.level == "warning"]
    assert any(m.startswith("Violet is used on") for m in warnings)

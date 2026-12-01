"""
Test-step generation, relay auto-assignment and recipe validation.

Step order (unchanged from v4's measurement matrix):
  1. the energizing winding's own taps (except the tap carrying the supply)
  2. other windings on the same side: full winding, then each tap
  3. windings on the other side:      full winding, then each tap

Each step comes from a ratio rule stored in the recipe. Rules are generated from
the topology with stable ids (auto_<winding>, auto_<winding>_tap<N>) so the
operator's enable/tolerance edits survive a re-generate.
"""
from __future__ import annotations

from typing import List, Optional

from pydantic import BaseModel

from dtect.domain.recipe import (
    SUPPLY_LEVELS, WIRE_COLORS, Recipe, Rule, Segment, Winding, is_valid_id, parse_node,
)
from dtect.domain.routing import (
    A1, A2, B, MAX_ENERGIZE_TAPS, Route, RoutingError, route_a, route_b,
)


class Step(BaseModel):
    index: int
    rule_id: str
    label: str
    winding_id: str
    tap_index: Optional[int] = None
    energizing_tap: bool = False
    nominal_voltage: float
    excitation_nominal: float
    tolerance_percent: float
    minimum_absolute_delta: float
    critical: bool = True
    phase_check: bool = False
    route: Optional[dict] = None       # Route.to_json(), None when unroutable
    route_error: Optional[str] = None


class Issue(BaseModel):
    level: str      # "error" | "warning"
    message: str
    where: str = ""


# ── labels ──────────────────────────────────────────────────────────────────

def point_label(w: Winding, tap_index: Optional[int]) -> str:
    if tap_index is None:
        return f"{w.id} full winding"
    tap = w.taps[tap_index]
    return f"{w.id} tap {tap.label or tap_index + 1}"


# ── rule generation ─────────────────────────────────────────────────────────

def _points(recipe: Recipe):
    """(winding, tap_index|None, nominal) in measurement order."""
    ew = recipe.energize_winding
    if ew is None:
        return []
    et = recipe.auto_matrix.energize_tap_index
    pts = [(ew, i, t.voltage) for i, t in enumerate(ew.taps) if i != et]
    if recipe.is_primary(ew.id):
        same, other = recipe.primary, recipe.secondary
    else:
        same, other = recipe.secondary, recipe.primary
    for w in [*[w for w in same if w.id != ew.id], *other]:
        pts.append((w, None, w.voltage))
        pts.extend((w, i, t.voltage) for i, t in enumerate(w.taps))
    return pts


def generate_rules(recipe: Recipe) -> List[Rule]:
    """Build the full rule sweep from the topology, keeping edits to existing rules."""
    ew = recipe.energize_winding
    if ew is None:
        return []
    et = recipe.auto_matrix.energize_tap_index
    exc = Segment(node_a=ew.id,
                  node_b=f"{ew.id}:tap{et}" if et is not None else f"{ew.id}:end",
                  nominal_voltage=recipe.excitation_nominal())
    previous = {r.id: r for r in recipe.ratio_rules}
    rules = []
    for w, ti, nominal in _points(recipe):
        rid = f"auto_{w.id}" + (f"_tap{ti}" if ti is not None else "")
        meas = Segment(node_a=w.id,
                       node_b=f"{w.id}:tap{ti}" if ti is not None else f"{w.id}:end",
                       nominal_voltage=nominal)
        old = previous.get(rid)
        rules.append(Rule(
            id=rid, excitation_segment=exc, measurement_segment=meas,
            tolerance_percent=old.tolerance_percent if old else recipe.test.tolerance_percent,
            minimum_absolute_delta=(old.minimum_absolute_delta if old
                                    else recipe.test.minimum_absolute_delta),
            critical=old.critical if old else True,
            enabled=old.enabled if old else True,
            _label=f"{point_label(w, ti)} ({nominal:g} V)",
        ))
    return rules


# ── relay auto-assignment ───────────────────────────────────────────────────

def auto_assign_relays(recipe: Recipe) -> Recipe:
    """Number every node: energizing taps -> 37-40, other starts -> 1-16, ends/taps -> 17-32.
    Pin number = relay number; the energizing winding's mains wires become EN+/EN-."""
    r = recipe.model_copy(deep=True)
    ew_id = r.auto_matrix.energize_winding
    next_a1, next_a2, next_b = iter(A1), iter(A2), iter(B)

    def take(it, what):
        try:
            return next(it)
        except StopIteration:
            raise RoutingError(f"Not enough {what} relays for this transformer") from None

    ew = r.winding(ew_id) if ew_id else None
    if ew is not None:
        if len(ew.taps) > MAX_ENERGIZE_TAPS:
            raise RoutingError(f"The energizing winding {ew.id} has {len(ew.taps)} taps; "
                               f"only {MAX_ENERGIZE_TAPS} primary-tap relays (37-40) exist")
        ew.relay_a = ew.relay_b = None
        ew.start_pin, ew.end_pin = "EN+", "EN-"
        for tap in ew.taps:
            tap.relay_b = tap.pin = take(next_b, "primary-tap (37-40)")
    for w in r.windings:
        if ew is not None and w.id == ew.id:
            continue
        w.relay_a = w.start_pin = take(next_a1, "start (1-16)")
        w.relay_b = w.end_pin = take(next_a2, "end/tap (17-32)")
        for tap in w.taps:
            tap.relay_b = tap.pin = take(next_a2, "end/tap (17-32)")
    return r


# ── steps ───────────────────────────────────────────────────────────────────

def _node_relay(recipe: Recipe, node_id: str) -> Optional[int]:
    wid, ti, is_end = parse_node(node_id)
    w = recipe.winding(wid)
    if w is None:
        return None
    if ti is not None:
        return w.taps[ti].relay_b if 0 <= ti < len(w.taps) else None
    return w.relay_b if is_end else w.relay_a


def _rule_to_step(recipe: Recipe, index: int, rule: Rule, phase_enabled: bool) -> Step:
    meas = rule.measurement_segment
    wid, _, _ = parse_node(meas.node_a)
    _, tap_b, _ = parse_node(meas.node_b)
    _, tap_a, _ = parse_node(meas.node_a)
    tap_index = tap_b if tap_b is not None else tap_a
    w = recipe.winding(wid)
    ew_id = recipe.auto_matrix.energize_winding
    energizing = w is not None and w.id == ew_id

    route: Optional[Route] = None
    error = None
    try:
        if w is None:
            raise RoutingError(f"winding '{wid}' does not exist")
        if energizing:
            if tap_index is None:
                raise RoutingError(f"{w.id} is the energizing winding; its full voltage is read by V1")
            if not 0 <= tap_index < len(w.taps):
                raise RoutingError(f"{w.id} has no tap {tap_index}")
            route = route_b(w.taps[tap_index].relay_b, point_label(w, tap_index))
        else:
            route = route_a(_node_relay(recipe, meas.node_a), _node_relay(recipe, meas.node_b),
                            rule.label or f"{meas.node_a}-{meas.node_b}")
    except (RoutingError, IndexError) as exc:
        error = str(exc)

    exc_nominal = rule.excitation_segment.nominal_voltage or recipe.excitation_nominal()
    nominal = meas.nominal_voltage
    if not nominal and w is not None:
        # Rule copy not filled in: use the winding/tap voltage from the topology.
        if tap_index is None:
            nominal = w.voltage
        elif 0 <= tap_index < len(w.taps):
            nominal = w.taps[tap_index].voltage
    return Step(
        index=index, rule_id=rule.id,
        label=rule.label or (point_label(w, tap_index) if w else meas.node_a),
        winding_id=wid, tap_index=tap_index, energizing_tap=energizing,
        nominal_voltage=nominal, excitation_nominal=exc_nominal,
        tolerance_percent=rule.tolerance_percent,
        minimum_absolute_delta=rule.minimum_absolute_delta,
        critical=rule.critical,
        # Phase: full windings only. Primary-loop taps share the energized winding's start,
        # so their polarity is fixed by construction and a phase check adds nothing.
        phase_check=phase_enabled and recipe.test.phase_check and not energizing
        and tap_index is None,
        route=route.to_json() if route else None, route_error=error,
    )


def build_steps(recipe: Recipe, phase_enabled: bool = True) -> List[Step]:
    """Enabled rules -> executable steps. Recipes without rules get a generated sweep."""
    rules = recipe.ratio_rules or generate_rules(recipe)
    enabled = [r for r in rules if r.enabled]
    return [_rule_to_step(recipe, i, r, phase_enabled) for i, r in enumerate(enabled)]


# ── validation ──────────────────────────────────────────────────────────────

def validate_recipe(recipe: Recipe) -> List[Issue]:
    issues: List[Issue] = []

    def err(msg, where=""):
        issues.append(Issue(level="error", message=msg, where=where))

    def warn(msg, where=""):
        issues.append(Issue(level="warning", message=msg, where=where))

    if not recipe.name.strip():
        err("Give the transformer a name", "details")
    if not is_valid_id(recipe.transformer_id):
        err("ID may use only lower-case letters, digits, - and _", "details")
    if recipe.test.supply_level not in SUPPLY_LEVELS:
        err(f"Input voltage must be one of {', '.join(map(str, SUPPLY_LEVELS))} V", "details")

    ids = [w.id for w in recipe.windings]
    if not ids:
        err("Add at least one primary and one secondary winding", "windings")
    for dup in sorted({i for i in ids if ids.count(i) > 1}):
        err(f"Winding name {dup} is used twice", "windings")
    for w in recipe.windings:
        if w.voltage <= 0:
            warn(f"{w.id}: voltage is not set", "windings")
        for i, t in enumerate(w.taps):
            if t.voltage <= 0:
                warn(f"{point_label(w, i)}: voltage is not set", "windings")

    ew = recipe.energize_winding
    if ew is None:
        err("Choose which winding is energized", "windings")
    else:
        if not recipe.is_primary(ew.id):
            warn(f"The energized winding {ew.id} is a secondary winding", "windings")
        if len(ew.taps) > MAX_ENERGIZE_TAPS:
            err(f"{ew.id} has {len(ew.taps)} taps; at most {MAX_ENERGIZE_TAPS} can be measured",
                "windings")
        if recipe.excitation_nominal() <= 0:
            err(f"Set the voltage of the energized winding {ew.id}", "windings")

    # relay ranges + duplicates
    used = {}
    ew_id = ew.id if ew else None
    for w in recipe.windings:
        nodes = []
        if w.id != ew_id:
            nodes += [(f"{w.id} start", w.relay_a, A1, "1-16"),
                      (f"{w.id} end", w.relay_b, A2, "17-32")]
            nodes += [(point_label(w, i), t.relay_b, A2, "17-32") for i, t in enumerate(w.taps)]
        else:
            nodes += [(point_label(w, i), t.relay_b, B, "37-40") for i, t in enumerate(w.taps)]
        for where, relay, allowed, rng in nodes:
            if relay is None:
                warn(f"{where}: no relay assigned (it will not be measured)", "relays")
                continue
            if relay not in allowed:
                err(f"{where}: relay {relay} must be in {rng}", "relays")
            if relay in used:
                err(f"Relay {relay} is used by both {used[relay]} and {where}", "relays")
            used.setdefault(relay, where)

    # Lead colours are checked by the operator, so two leads with one colour is a trap.
    by_color = {}
    for w in recipe.windings:
        by_color.setdefault(w.wire_color_start.lower(), []).append(f"{w.id} start")
        by_color.setdefault(w.wire_color_end.lower(), []).append(f"{w.id} end")
        for i, t in enumerate(w.taps):
            by_color.setdefault(t.wire_color.lower(), []).append(point_label(w, i))
    names = {hex_.lower(): name for name, hex_ in WIRE_COLORS.items()}
    for color, leads in by_color.items():
        if len(leads) > 1:
            warn(f"{names.get(color, color)} is used on {len(leads)} leads: {', '.join(leads)}", "relays")

    steps = build_steps(recipe)
    if not steps:
        err("There are no test steps; generate them on the Test steps page", "steps")
    for s in steps:
        if s.route_error:
            err(f"Step {s.index + 1} ({s.label}): {s.route_error}", "steps")
        if s.nominal_voltage <= 0:
            err(f"Step {s.index + 1} ({s.label}): expected voltage is not set", "steps")
    return issues

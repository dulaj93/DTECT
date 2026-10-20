"""
Transformer recipe — the JSON document that describes one transformer type.

The schema is the v4 one (so v4 files in recipes/ load unchanged) plus a small
`test` block for D-TECT run settings. Unknown v4-only fields (coords, meas_channel,
connection_style, tests, …) are ignored on load.

Node IDs used by rules:
    "P1"      winding start node
    "P1:end"  winding end node
    "P1:tap0" tap at index 0 of winding P1
"""
from __future__ import annotations

import re
from typing import List, Optional, Tuple, Union

from pydantic import BaseModel, ConfigDict, Field, model_validator

SUPPLY_LEVELS = (115, 230, 300, 400, 500, 600)

# Wire-colour palette (name -> hex). Single source of truth, also served to the UI.
WIRE_COLORS = {
    "Black": "#1a1a1a", "Brown": "#7c4a1e", "Red": "#dc2626", "Orange": "#ea580c",
    "Yellow": "#eab308", "Green": "#16a34a", "Blue": "#2563eb", "Violet": "#7c3aed",
    "Grey": "#6b7280", "Y/G": "#65a30d", "White": "#ffffff", "Clear": "#cbd5e1",
}

_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_\-]{0,63}$")


class _Model(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)


class Tap(_Model):
    label: str = ""
    voltage: float = 0.0          # nominal start -> tap at full excitation
    relay_b: Optional[int] = None  # A2 (17-32), or Group B (37-40) on the energizing winding
    pin: Optional[Union[int, str]] = None
    wire_color: str = "#16a34a"


class Winding(_Model):
    id: str
    voltage: float = 0.0
    relay_a: Optional[int] = None   # A1 (1-16) -> start node; None on the energizing winding
    relay_b: Optional[int] = None   # A2 (17-32) -> end node;  None on the energizing winding
    start_pin: Optional[Union[int, str]] = None
    end_pin: Optional[Union[int, str]] = None
    wire_color_start: str = "#2563eb"
    wire_color_end: str = "#dc2626"
    dot_polarity: bool = True
    winding_type: str = "basic_winding"
    taps: List[Tap] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _legacy_relay_names(cls, data):
        # v3/v4 back-compat: relay_id -> relay_a, end_relay -> relay_b
        if isinstance(data, dict):
            if data.get("relay_a") is None and data.get("relay_id") is not None:
                data["relay_a"] = data["relay_id"]
            if data.get("relay_b") is None and data.get("end_relay") is not None:
                data["relay_b"] = data["end_relay"]
        return data


class AutoMatrix(_Model):
    enabled: bool = True
    energize_winding: Optional[str] = None
    energize_tap_index: Optional[int] = None


class Segment(_Model):
    node_a: str
    node_b: str
    nominal_voltage: float = 0.0


class Rule(_Model):
    id: str
    excitation_segment: Segment
    measurement_segment: Segment
    tolerance_percent: float = 5.0
    minimum_absolute_delta: float = 0.1
    measurement_type: str = "AC"
    critical: bool = True
    enabled: bool = True
    label: str = Field("", alias="_label")


class TestSettings(_Model):
    supply_level: int = 230           # input-voltage tap of the source transformer (V)
    tolerance_percent: float = 5.0    # default for generated rules
    minimum_absolute_delta: float = 0.1
    phase_check: bool = True


class Recipe(_Model):
    name: str
    transformer_id: str
    type: str = ""
    rated_power_va: float = 0.0
    rated_frequency_hz: float = 50.0
    notes: str = ""
    primary: List[Winding] = Field(default_factory=list)
    secondary: List[Winding] = Field(default_factory=list)
    auto_matrix: AutoMatrix = Field(default_factory=AutoMatrix)
    ratio_rules: List[Rule] = Field(default_factory=list)
    test: TestSettings = Field(default_factory=TestSettings)

    @model_validator(mode="before")
    @classmethod
    def _default_supply_from_v4(cls, data):
        # v4 files have no `test` block. Never default them to 230 V blindly: a
        # 115 V primary must get 115 V. Use the energized segment's own voltage
        # (rounded to the nearest available tap of the source transformer).
        if isinstance(data, dict) and "test" not in data:
            nominal = _v4_excitation_nominal(data)
            if nominal > 0:
                level = min(SUPPLY_LEVELS, key=lambda lv: abs(lv - nominal))
                data = {**data, "test": {"supply_level": level}}
        return data

    # ── lookups ──────────────────────────────────────────────────────────
    @property
    def windings(self) -> List[Winding]:
        return [*self.primary, *self.secondary]

    def winding(self, wid: str) -> Optional[Winding]:
        return next((w for w in self.windings if w.id == wid), None)

    def is_primary(self, wid: str) -> bool:
        return any(w.id == wid for w in self.primary)

    @property
    def energize_winding(self) -> Optional[Winding]:
        wid = self.auto_matrix.energize_winding
        return self.winding(wid) if wid else None

    def excitation_nominal(self) -> float:
        """Nominal voltage of the energized segment (full winding or a tap)."""
        ew = self.energize_winding
        if ew is None:
            return 0.0
        ti = self.auto_matrix.energize_tap_index
        if ti is not None and 0 <= ti < len(ew.taps):
            return ew.taps[ti].voltage
        return ew.voltage

    def to_json(self) -> dict:
        return self.model_dump(mode="json", by_alias=True)


def _v4_excitation_nominal(data: dict) -> float:
    am = data.get("auto_matrix") or {}
    wid, ti = am.get("energize_winding"), am.get("energize_tap_index")
    for w in [*(data.get("primary") or []), *(data.get("secondary") or [])]:
        if isinstance(w, dict) and w.get("id") == wid:
            taps = w.get("taps") or []
            if ti is not None and 0 <= ti < len(taps):
                return float(taps[ti].get("voltage") or 0)
            return float(w.get("voltage") or 0)
    return 0.0


def is_valid_id(transformer_id: str) -> bool:
    return bool(_ID_RE.match(transformer_id or ""))


def slugify(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", (name or "").lower()).strip("_")
    return s[:64] or "transformer"


def parse_node(node_id: str) -> Tuple[str, Optional[int], bool]:
    """'P1' -> ('P1', None, False) · 'P1:end' -> ('P1', None, True) · 'P1:tap2' -> ('P1', 2, False)"""
    if ":" not in node_id:
        return node_id, None, False
    wid, suffix = node_id.split(":", 1)
    if suffix == "end":
        return wid, None, True
    if suffix.startswith("tap"):
        try:
            return wid, int(suffix[3:]), False
        except ValueError:
            pass
    return wid, None, False

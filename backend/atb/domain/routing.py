"""
Relay routing — which relays connect a measurement to the voltmeter (V2).

Relay board roles (verified on the bench, see docs/hardware.md):
    A1  RL1-16   measured winding START node  -> voltmeter + bus
    A2  RL17-32  measured winding END/TAP node -> voltmeter - bus
    RL33, RL34   gates for an A route (firmware closes them)
    RL35, RL36   gates for a B route  (firmware closes them)
    B   RL37-40  taps of the ENERGIZING winding (its start is hard-wired to + bus)

An A route closes one A1 + one A2 relay; a B route closes one B relay. A and B
routes are never active together — the firmware allows only one route at a time.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional

A1 = range(1, 17)
A2 = range(17, 33)
B = range(37, 41)
GATES_A = (33, 34)
GATES_B = (35, 36)
MAX_ENERGIZE_TAPS = len(B)


class RoutingError(ValueError):
    pass


@dataclass(frozen=True)
class Route:
    kind: str                 # "A" or "B"
    a1: Optional[int] = None
    a2: Optional[int] = None
    b: Optional[int] = None

    @property
    def relays(self) -> List[int]:
        """Every relay that is on while this route is active (gates included)."""
        if self.kind == "A":
            return [self.a1, self.a2, *GATES_A]
        return [self.b, *GATES_B]

    def to_json(self) -> dict:
        return {"kind": self.kind, "a1": self.a1, "a2": self.a2, "b": self.b,
                "relays": self.relays}


def route_a(a1: Optional[int], a2: Optional[int], context: str = "") -> Route:
    if a1 is None or a2 is None:
        raise RoutingError(f"{context}: needs a start relay (1-16) and an end/tap relay (17-32)")
    # Accept the two nodes in either order.
    if a1 in A2 and a2 in A1:
        a1, a2 = a2, a1
    if a1 not in A1:
        raise RoutingError(f"{context}: relay {a1} is not a start relay (1-16)")
    if a2 not in A2:
        raise RoutingError(f"{context}: relay {a2} is not an end/tap relay (17-32)")
    return Route("A", a1=a1, a2=a2)


def route_b(b: Optional[int], context: str = "") -> Route:
    if b is None:
        raise RoutingError(f"{context}: energizing-winding tap needs a relay (37-40)")
    if b not in B:
        raise RoutingError(f"{context}: relay {b} is not a primary-tap relay (37-40)")
    return Route("B", b=b)

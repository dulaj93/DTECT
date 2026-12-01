"""Bench status and Service-screen hardware actions."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from dtect.api.deps import bench, require_pin, runner
from dtect.domain.routing import route_a, route_b
from dtect.engine.runner import RunError, TestRunner
from dtect.hardware.bench import Bench

router = APIRouter(prefix="/api/bench", tags=["bench"])


class RouteBody(BaseModel):
    kind: str                 # "A" or "B"
    a1: Optional[int] = None
    a2: Optional[int] = None
    b: Optional[int] = None


class SupplyBody(BaseModel):
    level: Optional[int] = None


def _idle(r: TestRunner) -> None:
    if r.state == "running":
        raise RunError("A test is running — manual control is locked")


@router.get("")
def status(b: Bench = Depends(bench)):
    return b.status()


@router.get("/discover")
def discover(b: Bench = Depends(bench)):
    return b.discover()


@router.get("/console")
def console(since: int = 0, b: Bench = Depends(bench)):
    return b.comm.since(since)


@router.post("/open")
def open_all(b: Bench = Depends(bench)):
    """Always allowed (it is the safe direction)."""
    b.safe_off()
    return b.status()


@router.post("/route", dependencies=[Depends(require_pin)])
def set_route(body: RouteBody, b: Bench = Depends(bench), r: TestRunner = Depends(runner)):
    _idle(r)
    route = (route_a(body.a1, body.a2, "manual route") if body.kind.upper() == "A"
             else route_b(body.b, "manual route"))
    b.route(route)
    return b.status()


@router.post("/supply", dependencies=[Depends(require_pin)])
def set_supply(body: SupplyBody, b: Bench = Depends(bench), r: TestRunner = Depends(runner)):
    _idle(r)
    b.set_supply(body.level)
    return b.status()


@router.get("/phase", dependencies=[Depends(require_pin)])
def phase(b: Bench = Depends(bench)):
    r = b.phase_reading()
    return {"phase": r["in_phase"], "percent": r["percent"], "readings": r["readings"],
            "threshold": b.settings.run.phase_threshold_percent}

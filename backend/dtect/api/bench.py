"""Bench status and Service-screen hardware actions."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from dtect.api.deps import bench, local_bench, runner, service_user
from dtect.domain.routing import route_a, route_b
from dtect.engine.runner import TestRunner
from dtect.hardware.bench import Bench
from dtect.storage import workflow

router = APIRouter(prefix="/api/bench", tags=["bench"], dependencies=[Depends(service_user)])


class RouteBody(BaseModel):
    kind: str                 # "A" or "B"
    a1: Optional[int] = None
    a2: Optional[int] = None
    b: Optional[int] = None


class SupplyBody(BaseModel):
    level: Optional[int] = None


@router.get("")
def status(b: Bench = Depends(bench)):
    return b.status()


@router.get("/discover")
def discover(b: Bench = Depends(bench)):
    return b.discover()


@router.get("/console")
def console(since: int = 0, b: Bench = Depends(bench)):
    return b.comm.since(since)


@router.post("/open", dependencies=[Depends(local_bench)])
def open_all(b: Bench = Depends(bench), r: TestRunner = Depends(runner), user=Depends(service_user)):
    """Always allowed (it is the safe direction)."""
    r.stop(emergency=True)
    workflow.record(user["id"], "manual outputs off", b.settings.station_name)
    return b.status()


@router.post("/route", dependencies=[Depends(local_bench)])
def set_route(body: RouteBody, b: Bench = Depends(bench), r: TestRunner = Depends(runner), user=Depends(service_user)):
    with r.station_idle():
        route = (route_a(body.a1, body.a2, "manual route") if body.kind.upper() == "A"
                 else route_b(body.b, "manual route"))
        workflow.record(user["id"], "manual relay route", str(route.to_json()))
        b.route(route)
    return b.status()


@router.post("/supply", dependencies=[Depends(local_bench)])
def set_supply(body: SupplyBody, b: Bench = Depends(bench), r: TestRunner = Depends(runner), user=Depends(service_user)):
    with r.station_idle():
        workflow.record(user["id"], "manual supply", str(body.level))
        b.set_supply(body.level)
    return b.status()


@router.get("/phase", dependencies=[Depends(local_bench)])
def phase(b: Bench = Depends(bench), r: TestRunner = Depends(runner)):
    with r.station_idle():
        reading = b.phase_reading()
    return {"phase": reading["in_phase"], "percent": reading["percent"], "readings": reading["readings"],
            "threshold": b.settings.run.phase_threshold_percent}

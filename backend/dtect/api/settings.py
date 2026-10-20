"""Settings (PIN-protected writes) and service unlock."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from dtect.api.deps import require_pin, runner
from dtect.config import Settings, load_settings, save_settings
from dtect.engine.runner import RunError, TestRunner

router = APIRouter(prefix="/api", tags=["settings"])


class PinBody(BaseModel):
    pin: str


def _public(s: Settings) -> dict:
    d = s.model_dump()
    d["service_pin"] = ""          # never sent to the browser
    return d


@router.get("/settings")
def get_settings():
    return _public(load_settings())


@router.put("/settings", dependencies=[Depends(require_pin)])
def put_settings(new: Settings, request: Request, r: TestRunner = Depends(runner)):
    if r.state == "running":
        raise RunError("Settings cannot change while a test is running")
    old = load_settings()
    if not new.service_pin:
        new.service_pin = old.service_pin
    hardware_changed = (new.hardware != old.hardware or new.meters != old.meters
                        or new.supply.mode != old.supply.mode)
    save_settings(new)
    bench = request.app.state.bench
    if hardware_changed:
        bench.restart(new)        # reopen ports/meters with the new settings
    else:
        bench.settings = new
    return _public(new)


@router.post("/service/unlock")
def unlock(body: PinBody):
    if body.pin != load_settings().service_pin:
        raise HTTPException(403, "Wrong PIN")
    return {"ok": True}

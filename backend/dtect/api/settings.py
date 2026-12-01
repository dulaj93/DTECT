"""Settings (PIN-protected writes) and service unlock."""
from __future__ import annotations

import os
import subprocess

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


# Raspberry Pi maintenance command (installed by deploy/pi/setup_pi.sh).
DTECT_COMMAND = "/usr/local/bin/dtect"


def kiosk_exit_available() -> bool:
    return os.path.isfile(DTECT_COMMAND)


@router.post("/service/terminal", dependencies=[Depends(require_pin)])
def exit_to_terminal(r: TestRunner = Depends(runner)):
    """Leave the Pi kiosk and show the login prompt (a reboot returns to the kiosk)."""
    if r.state == "running":
        raise RunError("A test is running — stop it before leaving the kiosk")
    if not kiosk_exit_available():
        raise HTTPException(400, "Exit to terminal only works on the Raspberry Pi kiosk")
    # Detached: the command stops the kiosk browser that sent this request.
    proc = subprocess.Popen(["sudo", "-n", DTECT_COMMAND, "terminal"], start_new_session=True,
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        code = proc.wait(timeout=0.5)       # a refused sudo fails at once
    except subprocess.TimeoutExpired:
        return {"ok": True}                 # still running = accepted
    if code != 0:
        err = proc.stderr.read().decode(errors="replace").strip() if proc.stderr else ""
        raise HTTPException(500, f"Could not leave the kiosk: {err or f'exit code {code}'}. "
                                 "Re-run: sudo bash deploy/pi/setup_pi.sh")
    return {"ok": True}

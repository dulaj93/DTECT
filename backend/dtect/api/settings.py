"""Maintenance settings and station shutdown."""
from __future__ import annotations

import logging
import os
import subprocess

from fastapi import APIRouter, Depends, HTTPException, Request

from dtect.api.deps import local_bench, runner, service_user
from dtect.config import Settings, load_settings, save_settings, simulator_forced
from dtect.engine.runner import TestRunner
from dtect.storage import workflow

router = APIRouter(prefix="/api", tags=["settings"])
log = logging.getLogger(__name__)


@router.get("/settings", dependencies=[Depends(service_user)])
def get_settings():
    return load_settings()


@router.put("/settings", dependencies=[Depends(local_bench)])
def put_settings(new: Settings, request: Request, r: TestRunner = Depends(runner),
                 user=Depends(service_user)):
    if simulator_forced() and not new.hardware.simulate:
        raise HTTPException(409, "Restart without simulator mode to connect real hardware")
    with r.station_idle():
        old = load_settings()
        hardware_changed = (new.hardware != old.hardware or new.meters != old.meters
                            or new.supply.mode != old.supply.mode)
        save_settings(new)
        bench = request.app.state.bench
        if hardware_changed:
            bench.restart(new)
        else:
            bench.settings = new
        workflow.record(user["id"], "settings updated", new.station_name)
    return new


# Raspberry Pi maintenance command (installed by deploy/pi/setup_pi.sh).
DTECT_COMMAND = "/usr/local/bin/dtect"


def kiosk_exit_available() -> bool:
    return os.path.isfile(DTECT_COMMAND)


def _running_as_pi_service() -> bool:
    with open("/proc/self/cgroup", encoding="utf-8") as groups:
        return any(line.rstrip().endswith("/dtect.service") for line in groups)


def terminal_exit_available() -> bool:
    return kiosk_exit_available() and _running_as_pi_service()


@router.post("/service/terminal", dependencies=[Depends(local_bench)])
def exit_to_terminal(r: TestRunner = Depends(runner), user=Depends(service_user)):
    """Schedule a return to the Pi login prompt outside the backend service."""
    if not terminal_exit_available():
        raise HTTPException(400, "Exit to Raspberry Pi requires the installed Raspberry Pi service")
    with r.shutdown():
        if not r.bench.safe_off():
            raise HTTPException(409, "Shutdown commands were not confirmed. Check the station locally.")
        workflow.record(user["id"], "station shutdown", r.bench.settings.station_name)
        try:
            subprocess.run(["sudo", "-n", DTECT_COMMAND, "terminal"], check=True,
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=5)
        except (OSError, subprocess.SubprocessError) as exc:
            log.exception("Could not schedule kiosk exit")
            raise HTTPException(500, "Could not leave the kiosk. Check the installed D-TECT maintenance command "
                                     "and sudo rule.") from exc
        return {"ok": True}


@router.post("/station/poweroff", dependencies=[Depends(local_bench)])
def poweroff_station(request: Request, r: TestRunner = Depends(runner)):
    """Schedule an orderly system shutdown from the bench."""
    if request.url.hostname not in ("localhost", "127.0.0.1", "::1"):
        raise HTTPException(403, "Use the browser on the test bench")
    if not kiosk_exit_available():
        raise HTTPException(400, "System shutdown requires the installed D-TECT command")
    user = workflow.identity(request.cookies.get(workflow.COOKIE, ""))
    actor = user["id"] if user else "local sign-in screen"
    with r.shutdown(), r.bench.system_poweroff():
        workflow.record(actor, "system shutdown requested", r.bench.settings.station_name)
        try:
            subprocess.run(["sudo", "-n", DTECT_COMMAND, "poweroff"], check=True,
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=5)
        except (OSError, subprocess.SubprocessError) as exc:
            log.error("Could not schedule system shutdown: %s", exc)
            if isinstance(exc, subprocess.CalledProcessError):
                output = "\n".join(line.strip() for line in (exc.stderr, exc.stdout) if line and line.strip())
                if output:
                    log.error("Shutdown command output: %s", output)
            raise HTTPException(500, "Could not schedule system shutdown. "
                                "Refresh the D-TECT maintenance command and sudo rule.") from exc
    return {"ok": True}

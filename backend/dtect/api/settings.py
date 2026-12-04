"""Maintenance settings and station shutdown."""
from __future__ import annotations

import logging
import os
import signal
import subprocess

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request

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
        workflow.record(user["id"], "settings updated", new.station_name)
        save_settings(new)
        bench = request.app.state.bench
        if hardware_changed:
            bench.restart(new)
        else:
            bench.settings = new
    return new


# Raspberry Pi maintenance command (installed by deploy/pi/setup_pi.sh).
DTECT_COMMAND = "/usr/local/bin/dtect"


def kiosk_exit_available() -> bool:
    return os.path.isfile(DTECT_COMMAND)


def _running_as_pi_service() -> bool:
    with open("/proc/self/cgroup", encoding="utf-8") as groups:
        return any(line.rstrip().endswith("/dtect.service") for line in groups)


def _shut_down(terminal: subprocess.Popen | None = None) -> None:
    if terminal is not None:
        _, stderr = terminal.communicate()
        if terminal.returncode:
            log.error("Could not return to the Pi terminal: %s", stderr.decode(errors="replace").strip())
    # Uvicorn runs bench shutdown on SIGTERM, which systemd treats as a clean exit.
    os.kill(os.getpid(), signal.SIGTERM)


@router.post("/service/terminal", dependencies=[Depends(local_bench)])
def exit_to_terminal(background_tasks: BackgroundTasks, r: TestRunner = Depends(runner),
                     user=Depends(service_user)):
    """Stop D-TECT and return to the terminal on the Pi."""
    if not kiosk_exit_available():
        raise HTTPException(400, "Exit to terminal only works on the Raspberry Pi kiosk")
    with r.shutdown():
        workflow.record(user["id"], "station shutdown", r.bench.settings.station_name)
        if not _running_as_pi_service():
            background_tasks.add_task(_shut_down)
            return {"ok": True}

        # Restore the login prompt before shutting down the service that launched this command.
        proc = subprocess.Popen(["sudo", "-n", DTECT_COMMAND, "terminal"], start_new_session=True,
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        try:
            code = proc.wait(timeout=0.5)       # a refused sudo fails at once
        except subprocess.TimeoutExpired:
            background_tasks.add_task(_shut_down, proc)
            return {"ok": True}
        if code != 0:
            err = proc.stderr.read().decode(errors="replace").strip() if proc.stderr else ""
            raise HTTPException(500, f"Could not leave the kiosk: {err or f'exit code {code}'}. "
                                     "Re-run: sudo bash deploy/pi/setup_pi.sh")
        background_tasks.add_task(_shut_down)
        return {"ok": True}

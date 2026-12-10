"""Backup and restore for Maintenance and Administrator accounts."""
from __future__ import annotations

import logging
import sqlite3
import tempfile
from pathlib import Path
from typing import Literal

import anyio
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import ValidationError
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool

from dtect.api.deps import require_roles, runner, service_user, superadmin_user
from dtect.engine.runner import RunError, TestRunner
from dtect.storage import backups, windows_backup, workflow

router = APIRouter(prefix="/api/backups", tags=["backups"])
log = logging.getLogger(__name__)
Location = Literal["external", "recovery"]
admin_user = require_roles("admin")


def _storage_error(exc: Exception) -> HTTPException:
    log.warning("Backup storage error: %s", exc)
    if isinstance(exc, windows_backup.ShareError):
        return HTTPException(503, str(exc))
    return HTTPException(503, "Backup storage is unavailable or full. Check the destination and try again.")


@router.get("")
def status(user=Depends(service_user)):
    with workflow.database() as db:
        owner = db.execute("SELECT 1 FROM accounts WHERE role = 'superadmin'").fetchone()
    return {**backups.status(), "can_restore": user["role"] == "superadmin" or owner is None}


@router.get("/destination")
def get_destination(_=Depends(admin_user)):
    try:
        destination = windows_backup.load()
    except OSError as exc:
        raise _storage_error(exc) from exc
    return destination.public() if destination else None


@router.put("/destination")
async def save_destination(request: Request, user=Depends(admin_user)):
    try:
        destination = windows_backup.Destination.model_validate(await request.json())
    except ValidationError as exc:
        field = exc.errors(include_input=False, include_context=False)[0]["loc"]
        label = {"host": "server", "share": "share name", "domain": "domain", "username": "username",
                 "password": "password"}.get(field[0] if field else "")
        detail = f"Check the Windows {label}." if label else "Enter valid Windows backup settings."
        raise HTTPException(422, detail) from None
    except ValueError:
        raise HTTPException(422, "Enter valid Windows backup settings.") from None
    try:
        await run_in_threadpool(backups.set_destination, destination)
    except FileNotFoundError:
        raise HTTPException(503, "Windows share or backup folder was not found. Check the server and share name.") from None
    except OSError as exc:
        raise _storage_error(exc) from exc
    await run_in_threadpool(workflow.record, user["id"], "Windows backup destination saved", str(destination.folder))
    return destination.public()


@router.post("/save")
def save(user=Depends(service_user)):
    try:
        path = backups.manual()
    except (OSError, sqlite3.Error) as exc:
        raise _storage_error(exc) from exc
    workflow.record(user["id"], "backup saved", path.name)
    return {"name": path.name}


@router.get("/download")
def download(user=Depends(service_user)):
    with tempfile.NamedTemporaryFile(prefix="dtect-download-", delete=False) as handle:
        path = Path(handle.name)
    name = f"dtect-manual-{backups.stamp()}.sqlite3"
    try:
        backups.snapshot(path)
        workflow.record(user["id"], "backup downloaded", name)
    except (OSError, ValueError, sqlite3.Error) as exc:
        path.unlink(missing_ok=True)
        raise _storage_error(exc) from exc
    return FileResponse(path, filename=name, media_type="application/octet-stream",
                        background=BackgroundTask(path.unlink, missing_ok=True))


def _copy_saved(location: Location, name: str, target: Path) -> None:
    try:
        backups.copy_saved(location, name, target)
    except FileNotFoundError as exc:
        raise HTTPException(404, "Backup file not found.") from exc
    except OSError as exc:
        raise _storage_error(exc) from exc


@router.get("/files/{location}/{name}")
def get_file(location: Location, name: str, user=Depends(service_user)):
    staged = None
    try:
        destination = windows_backup.load() if location == "external" else None
        if destination is None:
            path = backups.saved_file(location, name)
        else:
            with tempfile.NamedTemporaryFile(prefix="dtect-download-", delete=False) as handle:
                staged = path = Path(handle.name)
            backups.copy_windows_saved(destination, name, path)
        workflow.record(user["id"], "backup downloaded", name)
    except Exception as exc:
        if staged:
            staged.unlink(missing_ok=True)
        if isinstance(exc, FileNotFoundError):
            raise HTTPException(404, "Backup file not found.") from exc
        if isinstance(exc, OSError):
            raise _storage_error(exc) from exc
        raise
    return FileResponse(path, filename=name, media_type="application/octet-stream",
                        background=BackgroundTask(staged.unlink, missing_ok=True) if staged else None)


@router.delete("/files/{location}/{name}")
def delete_file(location: Location, name: str, user=Depends(superadmin_user)):
    try:
        backups.delete_saved(location, name)
    except FileNotFoundError as exc:
        raise HTTPException(404, "Backup file not found.") from exc
    except OSError as exc:
        raise _storage_error(exc) from exc
    workflow.record(user["id"], "backup deleted", name)
    return {"ok": True}


def _apply(path: Path, label: str, r: TestRunner, request: Request) -> JSONResponse:
    token = request.cookies.get(workflow.COOKIE, "")
    try:
        with r.station_idle():
            user = workflow.identity(token)
            if not user or user["password_change_required"] or user["role"] not in workflow.SERVICE_ROLES:
                raise HTTPException(403, "Your session is no longer authorized to restore a backup.")
            if r.bench.route_now is not None or r.bench.supply_now is not None:
                raise RunError("Turn off the manual outputs before restoring a backup.")
            recovery = backups.restore(path, user["id"], label)
            r.finish()
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    except OSError as exc:
        raise _storage_error(exc) from exc
    response = JSONResponse({"recovery": recovery.name})
    response.delete_cookie(workflow.COOKIE)
    return response


@router.post("/restore/{location}/{name}")
def restore_saved(location: Location, name: str, request: Request, confirm: Literal["replace"],
                  r: TestRunner = Depends(runner), _=Depends(service_user)):
    with tempfile.TemporaryDirectory(prefix="dtect-restore-") as folder:
        path = Path(folder) / "saved.sqlite3"
        _copy_saved(location, name, path)
        return _apply(path, name, r, request)


@router.post("/restore")
async def restore_upload(request: Request, confirm: Literal["replace"], r: TestRunner = Depends(runner),
                         _=Depends(service_user)):
    if request.headers.get("content-type") != "application/octet-stream":
        raise HTTPException(415, "Upload a D-TECT recovery file.")
    try:
        with tempfile.TemporaryDirectory(prefix="dtect-restore-") as folder:
            path = Path(folder) / "upload.sqlite3"
            size = 0
            async with await anyio.open_file(path, "wb") as handle:
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > backups.MAX_UPLOAD_BYTES:
                        raise HTTPException(413, "The upload exceeds 1 GiB. Restore it from the mounted backup storage.")
                    await handle.write(chunk)
            return await run_in_threadpool(_apply, path, "uploaded recovery file", r, request)
    except OSError as exc:
        raise _storage_error(exc) from exc

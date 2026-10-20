"""Run screen: prepare a unit, confirm, stop, next unit."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from dtect.api.deps import runner
from dtect.engine.runner import TestRunner

router = APIRouter(prefix="/api/run", tags=["run"])


class PrepareBody(BaseModel):
    transformer_id: str
    operator: str = ""
    serial: str


class SerialBody(BaseModel):
    serial: str


@router.get("")
def state(r: TestRunner = Depends(runner)):
    return r.snapshot()


@router.post("/prepare")
def prepare(body: PrepareBody, r: TestRunner = Depends(runner)):
    return r.prepare(body.transformer_id, body.operator, body.serial)


@router.post("/confirm")
def confirm(r: TestRunner = Depends(runner)):
    return r.confirm()


@router.post("/cancel")
def cancel(r: TestRunner = Depends(runner)):
    return r.cancel()


@router.post("/stop")
def stop(r: TestRunner = Depends(runner)):
    return r.stop()


@router.post("/estop")
def estop(r: TestRunner = Depends(runner)):
    return r.stop(emergency=True)


@router.post("/next")
def next_unit(body: SerialBody, r: TestRunner = Depends(runner)):
    return r.next_unit(body.serial)


@router.post("/retry")
def retry(r: TestRunner = Depends(runner)):
    return r.retry()


@router.post("/finish")
def finish(r: TestRunner = Depends(runner)):
    return r.finish()

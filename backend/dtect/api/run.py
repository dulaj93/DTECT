"""Production runs at the test bench."""
from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from dtect.api.deps import local_bench, production_user, runner
from dtect.engine.runner import TestRunner
from dtect.storage.results import ORDER_REF_MAX

router = APIRouter(prefix="/api/run", tags=["run"], dependencies=[Depends(local_bench)])


class SerialBody(BaseModel):
    serial: str = Field(min_length=1, max_length=120)
    scan_id: UUID | None = None


class PrepareBody(SerialBody):
    transformer_id: str
    revision: int
    order_ref: str = Field(min_length=1, max_length=ORDER_REF_MAX)


class OrderBody(BaseModel):
    transformer_id: str
    revision: int
    order_ref: str = Field(min_length=1, max_length=ORDER_REF_MAX)


class OrderSession(BaseModel):
    order_id: UUID


class ScanBody(OrderSession):
    serial: str = Field(min_length=1, max_length=120)
    scan_id: UUID
    permit: UUID | None = None
    retry: bool = False


@router.get("")
def state(r: TestRunner = Depends(runner), user=Depends(production_user)):
    return r.snapshot_for(user["id"])


@router.get("/design")
def design(r: TestRunner = Depends(runner), user=Depends(production_user)):
    with r.control(user["id"]):
        if r.recipe is None:
            raise HTTPException(404, "Select a design first")
        return r.recipe.to_json()


@router.post("/prepare")
def prepare(body: PrepareBody, r: TestRunner = Depends(runner), user=Depends(production_user)):
    with r.control(user["id"], new_session=True):
        if r.order_id and r.operator == user["id"]:
            raise HTTPException(409, "Scan a serial number in the open order.")
        return r.prepare(body.transformer_id, user["id"], body.serial, body.revision,
                         scan_id=str(body.scan_id) if body.scan_id else None, order_ref=body.order_ref)


@router.post("/order")
def open_order(body: OrderBody, r: TestRunner = Depends(runner), user=Depends(production_user)):
    with r.control(user["id"], new_session=True):
        return r.open_order(body.transformer_id, body.revision, user["id"], body.order_ref)


@router.post("/arm")
def arm(body: OrderSession, r: TestRunner = Depends(runner), user=Depends(production_user)):
    with r.control(user["id"]):
        return r.arm_scan(str(body.order_id))


@router.post("/scan")
def scan(body: ScanBody, r: TestRunner = Depends(runner), user=Depends(production_user)):
    with r.control(user["id"]):
        return r.scan_unit(str(body.order_id), body.serial, str(body.scan_id),
                           str(body.permit) if body.permit else None, body.retry)


@router.post("/confirm")
def confirm(r: TestRunner = Depends(runner), user=Depends(production_user)):
    with r.control(user["id"]):
        return r.confirm()


@router.post("/cancel")
def cancel(r: TestRunner = Depends(runner), user=Depends(production_user)):
    with r.control(user["id"]):
        return r.cancel()


@router.post("/stop")
@router.post("/estop")
def stop(r: TestRunner = Depends(runner)):
    return r.stop(emergency=True, disclose=False)


@router.post("/next")
def next_unit(body: SerialBody, r: TestRunner = Depends(runner), user=Depends(production_user)):
    with r.control(user["id"]):
        if r.order_id:
            raise HTTPException(409, "Scan a serial number in the open order.")
        return r.next_unit(body.serial, str(body.scan_id) if body.scan_id else None)


@router.post("/retry")
def retry(r: TestRunner = Depends(runner), user=Depends(production_user)):
    with r.control(user["id"]):
        if r.order_id:
            raise HTTPException(409, "Select Retest in the open order.")
        return r.retry()


@router.post("/finish")
def finish(r: TestRunner = Depends(runner), user=Depends(production_user)):
    with r.control(user["id"]):
        return r.finish()

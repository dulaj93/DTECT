"""Saved unit results by order or date."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import PlainTextResponse

from dtect.api.deps import current_user, superadmin_user
from dtect.storage import results as store
from dtect.storage import workflow

router = APIRouter(prefix="/api/results", tags=["results"], dependencies=[Depends(current_user)])


@router.get("/days")
def days():
    return store.list_days()


@router.get("")
def list_results(day: Optional[str] = None, q: str = "", order_ref: str | None = None):
    return store.list_results(day, q, order_ref)


@router.get("/{day}/summary.csv")
def summary_csv(day: str):
    if day not in store.list_days():
        raise HTTPException(404, "No results for that day")
    return PlainTextResponse(store.summary_csv(day), media_type="text/csv", headers={
        "Content-Disposition": f'attachment; filename="dtect_summary_{day}.csv"'})


@router.get("/{day}/{stem}")
def get_result(day: str, stem: str):
    try:
        return store.load_result(f"{day}/{stem}")
    except (KeyError, ValueError):
        raise HTTPException(404, "Result not found")


@router.delete("/{day}/{stem}")
def delete_result(day: str, stem: str, user=Depends(superadmin_user)):
    result_id = f"{day}/{stem}"
    with workflow.database(write=True) as db:
        if not db.execute("DELETE FROM attempts WHERE id = ?", (result_id,)).rowcount:
            raise HTTPException(404, "Result not found")
        workflow.audit(db, user["id"], "result deleted", result_id)
    return {"ok": True}


@router.get("/{day}/{stem}/csv")
def get_result_csv(day: str, stem: str):
    r = get_result(day, stem)
    return PlainTextResponse(store.result_csv(r), media_type="text/csv", headers={
        "Content-Disposition": f'attachment; filename="{stem}.csv"'})

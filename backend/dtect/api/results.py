"""Saved unit results (files in data/results/)."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, PlainTextResponse

from dtect import config
from dtect.storage import results as store

router = APIRouter(prefix="/api/results", tags=["results"])


@router.get("/days")
def days():
    return store.list_days()


@router.get("")
def list_results(day: Optional[str] = None, q: str = ""):
    return store.list_results(day, q)


@router.get("/{day}/summary.csv")
def summary_csv(day: str):
    if day not in store.list_days():
        raise HTTPException(404, "No results for that day")
    return FileResponse(config.RESULTS_DIR / day / "summary.csv", media_type="text/csv",
                        filename=f"dtect_summary_{day}.csv")


@router.get("/{day}/{stem}")
def get_result(day: str, stem: str):
    try:
        return store.load_result(f"{day}/{stem}")
    except (KeyError, ValueError):
        raise HTTPException(404, "Result not found")


@router.get("/{day}/{stem}/csv")
def get_result_csv(day: str, stem: str):
    try:
        r = store.load_result(f"{day}/{stem}")
    except (KeyError, ValueError):
        raise HTTPException(404, "Result not found")
    return PlainTextResponse(store.result_csv(r), media_type="text/csv", headers={
        "Content-Disposition": f'attachment; filename="{stem}.csv"'})

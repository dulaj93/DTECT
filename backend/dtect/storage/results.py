"""
Test results as plain files (no database).

    data/results/2026-10-21/
        093012_noratel1_SN1234.json   one file per tested unit (full detail)
        summary.csv                   one row per unit, appended as units finish
"""
from __future__ import annotations

import csv
import io
import json
import re
from pathlib import Path
from typing import List, Optional

from dtect import config

SUMMARY_FIELDS = ["time", "transformer_id", "transformer", "serial", "operator", "verdict",
                  "passed_steps", "total_steps", "applied_voltage", "result_id"]
STEP_FIELDS = ["index", "label", "nominal_voltage", "expected", "measured", "deviation",
               "deviation_percent", "window", "spread", "phase", "phase_percent", "checks", "passed",
               "error"]

_SAFE = re.compile(r"[^A-Za-z0-9_\-]+")


def _safe(s: str) -> str:
    return _SAFE.sub("-", s or "").strip("-")[:40] or "unit"


def save_result(result: dict) -> str:
    """Write one unit result; returns its id ('<date>/<file stem>')."""
    started = result["started_at"]                      # ISO string
    day, clock = started[:10], started[11:19].replace(":", "")
    folder = config.RESULTS_DIR / day
    folder.mkdir(parents=True, exist_ok=True)
    stem = f"{clock}_{_safe(result['transformer_id'])}_{_safe(result.get('serial', ''))}"
    n, path = 1, folder / f"{stem}.json"
    while path.exists():
        n += 1
        path = folder / f"{stem}_{n}.json"
    result_id = f"{day}/{path.stem}"
    result["result_id"] = result_id
    path.write_text(json.dumps(result, indent=2, ensure_ascii=False), "utf-8")

    summary = folder / "summary.csv"
    new = not summary.exists()
    with summary.open("a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=SUMMARY_FIELDS, extrasaction="ignore")
        if new:
            w.writeheader()
        w.writerow({**result, "time": started[11:19], "transformer": result.get("transformer_name")})
    return result_id


def _file(result_id: str) -> Path:
    day, _, stem = result_id.partition("/")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day) or not re.fullmatch(r"[A-Za-z0-9_\-]+", stem):
        raise ValueError("bad result id")
    return config.RESULTS_DIR / day / f"{stem}.json"


def load_result(result_id: str) -> dict:
    p = _file(result_id)
    if not p.exists():
        raise KeyError(result_id)
    return json.loads(p.read_text("utf-8"))


def list_days() -> List[str]:
    if not config.RESULTS_DIR.exists():
        return []
    return sorted((d.name for d in config.RESULTS_DIR.iterdir()
                   if d.is_dir() and re.fullmatch(r"\d{4}-\d{2}-\d{2}", d.name)), reverse=True)


def list_results(day: Optional[str] = None, query: str = "") -> List[dict]:
    """Unit summaries for one day (default: the latest day with results), newest first."""
    days = list_days()
    day = day or (days[0] if days else None)
    if not day or day not in days:
        return []
    q = query.lower().strip()
    out = []
    for p in sorted((config.RESULTS_DIR / day).glob("*.json"), reverse=True):
        try:
            r = json.loads(p.read_text("utf-8"))
        except Exception:
            continue
        row = {k: r.get(k) for k in SUMMARY_FIELDS}
        row["transformer"] = r.get("transformer_name")
        row["started_at"] = r.get("started_at")
        if q and q not in " ".join(str(v) for v in row.values()).lower():
            continue
        out.append(row)
    return out


def result_csv(result: dict) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    for k in ("transformer_name", "transformer_id", "serial", "operator", "started_at",
              "verdict", "applied_voltage", "station"):
        w.writerow([k, result.get(k)])
    w.writerow([])
    dw = csv.DictWriter(buf, fieldnames=STEP_FIELDS, extrasaction="ignore")
    dw.writeheader()
    for s in result.get("steps", []):
        dw.writerow(s)
    return buf.getvalue()

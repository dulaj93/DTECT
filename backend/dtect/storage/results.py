"""SQLite test attempts and import of historical JSON results."""
from __future__ import annotations

import csv
import io
import json
import logging
import re
from uuid import uuid4
from typing import List, Optional

from dtect import config
from dtect.storage import workflow

SUMMARY_FIELDS = ["time", "transformer_id", "transformer", "serial", "operator", "verdict",
                  "passed_steps", "total_steps", "applied_voltage", "result_id", "revision", "order_ref"]
ORDER_REF_MAX = 120
STEP_FIELDS = ["index", "label", "nominal_voltage", "expected", "measured", "deviation",
               "deviation_percent", "window", "spread", "phase", "phase_percent", "checks", "passed",
               "error"]

_SAFE = re.compile(r"[^A-Za-z0-9_\-]+")


def _safe(s: str) -> str:
    return _SAFE.sub("-", s or "").strip("-")[:40] or "unit"


def order_reference(value: str) -> str:
    value = value.strip()
    if not value or len(value) > ORDER_REF_MAX or not value.isprintable():
        raise ValueError("Enter a valid order reference.")
    return value


def save_result(result: dict) -> str:
    """Write one unit result; returns its id ('<date>/<file stem>')."""
    started = result["started_at"]
    day, clock = started[:10], started[11:19].replace(":", "")
    stem = f"{clock}_{_safe(result['transformer_id'])}_{_safe(result.get('serial', ''))}_{uuid4().hex}"
    result_id = f"{day}/{stem}"
    result["result_id"] = result_id
    with workflow.database(write=True) as db:
        db.execute("INSERT INTO attempts VALUES (?, ?, ?)", (result_id, day, json.dumps(result)))
    return result_id


def import_legacy(db) -> None:
    """Import once so legacy attempts are included in the same recovery copy."""
    for path in config.RESULTS_DIR.glob("*/*.json"):
        day, stem = path.parent.name, path.stem
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day) or not re.fullmatch(r"[A-Za-z0-9_-]+", stem):
            continue
        try:
            result = json.loads(path.read_text("utf-8"))
            if not isinstance(result, dict) or not isinstance(result.get("steps"), list):
                raise ValueError("missing test result data")
        except (ValueError, OSError) as exc:
            logging.getLogger(__name__).warning("Skipping unreadable legacy result %s: %s", path, exc)
            continue
        result_id = f"{day}/{stem}"
        result["result_id"] = result_id
        db.execute("INSERT OR IGNORE INTO attempts VALUES (?, ?, ?)", (result_id, day, json.dumps(result)))


def load_result(result_id: str) -> dict:
    with workflow.database() as db:
        row = db.execute("SELECT payload FROM attempts WHERE id = ?", (result_id,)).fetchone()
        if row:
            return json.loads(row["payload"])
    raise KeyError(result_id)


def list_days() -> List[str]:
    with workflow.database() as db:
        return [row["day"] for row in db.execute("SELECT DISTINCT day FROM attempts ORDER BY day DESC")]


def list_results(day: Optional[str] = None, query: str = "", order_ref: str | None = None) -> List[dict]:
    """Unit summaries for an order across dates, or for one day."""
    q = query.lower().strip()
    out = []
    with workflow.database() as db:
        if order_ref is not None:
            records = db.execute("SELECT payload FROM attempts WHERE json_extract(payload, '$.order_ref') = ?",
                                 (order_reference(order_ref),))
        else:
            records = db.execute("SELECT payload FROM attempts WHERE day = coalesce(?, (SELECT max(day) FROM attempts))",
                                 (day or None,))
        rows = [json.loads(row["payload"]) for row in records]
    for r in sorted(rows, key=lambda row: row.get("started_at") or "", reverse=True):
        row = {k: r.get(k) for k in SUMMARY_FIELDS}
        row["transformer"] = r.get("transformer_name")
        row["started_at"] = r.get("started_at")
        row["time"] = (r.get("started_at") or "")[11:19]
        if q and q not in " ".join(str(v) for v in row.values()).lower():
            continue
        out.append(row)
    return out


def _csv_value(value):
    if isinstance(value, str) and (value.lstrip().startswith(("=", "+", "-", "@"))
                                   or value.startswith(("\t", "\r", "\n"))):
        return "'" + value
    return value


def result_csv(result: dict) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    for k in ("transformer_name", "transformer_id", "serial", "operator", "started_at",
              "verdict", "applied_voltage", "station", "revision", "order_ref"):
        w.writerow([k, _csv_value(result.get(k))])
    w.writerow([])
    dw = csv.DictWriter(buf, fieldnames=STEP_FIELDS, extrasaction="ignore")
    dw.writeheader()
    for s in result.get("steps", []):
        dw.writerow({key: _csv_value(value) for key, value in s.items()})
    return buf.getvalue()


def summary_csv(day: str) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=SUMMARY_FIELDS, extrasaction="ignore")
    writer.writeheader()
    writer.writerows({key: _csv_value(value) for key, value in row.items()} for row in list_results(day))
    return buf.getvalue()

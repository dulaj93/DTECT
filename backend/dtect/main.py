"""
D-TECT web application.

    python -m uvicorn dtect.main:app --app-dir backend --host 0.0.0.0 --port 8000

Serves the built frontend from dtect/web/, the REST API under /api and live data on /ws.
"""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from ipaddress import ip_address
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from dtect import config
from dtect.api import accounts as accounts_api
from dtect.api import backups as backups_api
from dtect.api import bench as bench_api
from dtect.api import recipes as recipes_api
from dtect.api import results as results_api
from dtect.api import run as run_api
from dtect.api import settings as settings_api
from dtect.api import ws as ws_api
from dtect.api.deps import is_local
from dtect.engine.runner import RunError, TestRunner
from dtect.hardware.bench import Bench
from dtect.hardware.relay_board import BoardError
from dtect.domain.routing import RoutingError
from dtect.storage.recipes import RecipeNotFound
from dtect.storage import workflow

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("dtect")

VERSION = "1.0.0"


@asynccontextmanager
async def lifespan(app: FastAPI):
    workflow.initialize()
    settings = config.load_settings()
    bench = Bench(settings)
    bench.start()
    runner = TestRunner(bench)
    app.state.bench, app.state.runner = bench, runner
    ws_api.hub.loop = asyncio.get_running_loop()
    runner.subscribe(lambda snap: ws_api.hub.publish({"type": "run", "data": snap}))
    ticker = asyncio.create_task(ws_api.bench_ticker(app))
    log.info("D-TECT %s started (%s)", VERSION, "SIMULATOR" if bench.simulated else "bench hardware")
    yield
    ticker.cancel()
    runner.stop()
    bench.stop()


app = FastAPI(title="D-TECT — Dulaj's Transformer Evaluation & Check Tool", version=VERSION, lifespan=lifespan)

for module in (accounts_api, recipes_api, run_api, bench_api, results_api, settings_api, backups_api, ws_api):
    app.include_router(module.router)


@app.middleware("http")
async def check_origin(request: Request, call_next):
    lan_http = False
    if request.url.scheme == "http" and config.HTTP_LAN_SUBNET is not None and request.client is not None:
        try:
            lan_http = ip_address(request.client.host) in config.HTTP_LAN_SUBNET
        except ValueError:
            pass
    if request.url.scheme != "https" and not (is_local(request) or lan_http):
        if request.url.path.startswith("/api/"):
            return JSONResponse(status_code=403, content={"detail": "Open D-TECT over HTTPS from another computer"})
        return HTMLResponse("<h1>D-TECT requires HTTPS over the local network</h1>", status_code=403)
    origin = request.headers.get("origin")
    if request.method not in {"GET", "HEAD", "OPTIONS"} and origin:
        if urlsplit(origin).netloc != request.headers.get("host"):
            return JSONResponse(status_code=403, content={"detail": "Use the D-TECT application directly"})
    response = await call_next(request)
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


# Friendly errors: the UI shows `detail` to the operator.
@app.exception_handler(RunError)
@app.exception_handler(BoardError)
@app.exception_handler(RoutingError)
@app.exception_handler(ValueError)
async def _bad_request(_: Request, exc: Exception):
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(RecipeNotFound)
async def _not_found(_: Request, exc: Exception):
    return JSONResponse(status_code=404, content={"detail": f"Transformer {exc} not found"})


@app.get("/api/health")
def health(request: Request):
    status = {"ok": True, "version": VERSION}
    if is_local(request):
        status["station_busy"] = request.app.state.runner.state in ("confirm", "running")
    return status


# ── frontend (single-page app) ──────────────────────────────────────────────
if (config.WEB_DIR / "assets").exists():
    app.mount("/assets", StaticFiles(directory=config.WEB_DIR / "assets"), name="assets")


@app.get("/{path:path}", include_in_schema=False)
def spa(path: str):
    target = config.WEB_DIR / path
    if path and target.is_file() and config.WEB_DIR in target.resolve().parents:
        return FileResponse(target)
    index = config.WEB_DIR / "index.html"
    if index.exists():
        # Always revalidate the page, so a rebuilt frontend (new hashed assets) is picked
        # up on the next load instead of the browser running a cached old version.
        return FileResponse(index, headers={"Cache-Control": "no-cache"})
    return HTMLResponse("<h2>D-TECT backend is running.</h2><p>The frontend has not been built yet "
                        "(cd frontend && npm install && npm run build).</p>")

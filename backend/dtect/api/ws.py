"""Authenticated local bench updates."""
from __future__ import annotations

import asyncio
import json
import logging
from urllib.parse import urlsplit

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from dtect.api.deps import is_local
from dtect.engine.runner import TestRunner
from dtect.storage import workflow

log = logging.getLogger(__name__)
router = APIRouter()
BENCH_ROLES = ("operator", *workflow.SERVICE_ROLES)


class Hub:
    def __init__(self) -> None:
        self.clients: set[WebSocket] = set()
        self.loop: asyncio.AbstractEventLoop | None = None

    async def send(self, ws: WebSocket, message: dict, user: dict) -> None:
        if message["type"] == "run":
            if user["role"] == "maintenance":
                return
            message = {**message, "data": TestRunner.visible(message["data"], user["id"])}
        await ws.send_text(json.dumps(message, default=str))

    async def send_all(self, message: dict) -> None:
        for ws in list(self.clients):
            try:
                user = workflow.identity(ws.cookies.get(workflow.COOKIE, ""))
                if not user or user["password_change_required"] or user["role"] not in BENCH_ROLES:
                    self.clients.discard(ws)
                    await ws.close(code=1008)
                    continue
                await self.send(ws, message, user)
            except Exception:
                self.clients.discard(ws)

    def publish(self, message: dict) -> None:
        if self.loop and self.clients:
            asyncio.run_coroutine_threadsafe(self.send_all(message), self.loop)


hub = Hub()


async def bench_ticker(app) -> None:
    while True:
        try:
            if hub.clients:
                await hub.send_all({"type": "bench", "data": app.state.bench.status()})
        except Exception:
            log.exception("bench ticker")
        await asyncio.sleep(0.5)


@router.websocket("/ws")
async def websocket(ws: WebSocket):
    origin = ws.headers.get("origin")
    user = workflow.identity(ws.cookies.get(workflow.COOKIE, ""))
    if (not is_local(ws) or not user or user["password_change_required"] or user["role"] not in BENCH_ROLES
            or (origin and urlsplit(origin).netloc != ws.headers.get("host"))):
        await ws.close(code=1008)
        return
    await ws.accept()
    hub.clients.add(ws)
    app = ws.app
    try:
        await hub.send(ws, {"type": "run", "data": app.state.runner.snapshot()}, user)
        await hub.send(ws, {"type": "bench", "data": app.state.bench.status()}, user)
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        hub.clients.discard(ws)

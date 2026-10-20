"""
One WebSocket (/ws) for live data:
    {"type": "run",   "data": runner snapshot}   on every runner change
    {"type": "bench", "data": bench status}      twice a second
"""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Set

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

log = logging.getLogger(__name__)
router = APIRouter()


class Hub:
    def __init__(self) -> None:
        self.clients: Set[WebSocket] = set()
        self.loop: asyncio.AbstractEventLoop | None = None

    async def send_all(self, message: dict) -> None:
        text = json.dumps(message, default=str)
        for ws in list(self.clients):
            try:
                await ws.send_text(text)
            except Exception:
                self.clients.discard(ws)

    def publish(self, message: dict) -> None:
        """Thread-safe: callable from the runner / hardware threads."""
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
    await ws.accept()
    hub.clients.add(ws)
    app = ws.app
    await ws.send_text(json.dumps({"type": "run", "data": app.state.runner.snapshot()}, default=str))
    await ws.send_text(json.dumps({"type": "bench", "data": app.state.bench.status()}, default=str))
    try:
        while True:
            await ws.receive_text()          # clients don't send anything; keeps the socket open
    except WebSocketDisconnect:
        pass
    finally:
        hub.clients.discard(ws)

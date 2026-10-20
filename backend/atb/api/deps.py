"""Shared objects for the API routers (created once in main.lifespan)."""
from __future__ import annotations

from fastapi import Header, HTTPException, Request

from atb.config import load_settings
from atb.engine.runner import TestRunner
from atb.hardware.bench import Bench


def bench(request: Request) -> Bench:
    return request.app.state.bench


def runner(request: Request) -> TestRunner:
    return request.app.state.runner


def require_pin(x_service_pin: str = Header(default="")) -> None:
    """Service actions (manual relays, settings) need the service PIN."""
    if x_service_pin != load_settings().service_pin:
        raise HTTPException(status_code=403, detail="Service PIN required")

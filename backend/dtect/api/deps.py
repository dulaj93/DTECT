"""Shared bench objects and request authorization."""
from __future__ import annotations

from fastapi import Depends, HTTPException, Request

from dtect.engine.runner import TestRunner
from dtect.hardware.bench import Bench
from dtect.storage import workflow


def bench(request: Request) -> Bench:
    return request.app.state.bench


def runner(request: Request) -> TestRunner:
    return request.app.state.runner


def session_user(request: Request) -> dict:
    user = workflow.identity(request.cookies.get(workflow.COOKIE, ""))
    if user is None:
        raise HTTPException(401, "Sign in to continue")
    return user


def current_user(user=Depends(session_user)) -> dict:
    if user["password_change_required"]:
        raise HTTPException(403, "Change your temporary password to continue")
    return user


def require_roles(*roles: str):
    def allowed(user=Depends(current_user)):
        if user["role"] not in roles and not (user["role"] == "superadmin" and "admin" in roles):
            raise HTTPException(403, "Your role cannot perform this action")
        return user

    return allowed


def is_local(connection) -> bool:
    return connection.client is not None and connection.client.host in ("127.0.0.1", "::1")


def local_bench(request: Request) -> None:
    if not is_local(request):
        raise HTTPException(403, "Use the browser on the test bench")


service_user = require_roles(*workflow.SERVICE_ROLES)
production_user = require_roles("operator", "admin")
superadmin_user = require_roles("superadmin")

"""Named accounts and browser sessions."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from dtect.api.deps import is_local, require_roles, runner, session_user, superadmin_user
from dtect.engine.runner import TestRunner
from dtect.storage import workflow as store

router = APIRouter(prefix="/api", tags=["accounts"])
account_manager = require_roles("admin", "supervisor")


class Credentials(BaseModel):
    id: str = Field(min_length=1, max_length=40)
    password: str = Field(min_length=1, max_length=store.PASSWORD_MAX)


class AccountUpdate(BaseModel):
    role: str
    password: str | None = Field(default=None, max_length=store.PASSWORD_MAX)
    active: bool = True


class PasswordChange(BaseModel):
    current_password: str = Field(min_length=1, max_length=store.PASSWORD_MAX)
    new_password: str = Field(max_length=store.PASSWORD_MAX)


@router.post("/login")
def login(body: Credentials, request: Request, response: Response):
    token = store.login(body.id, body.password)
    user = store.identity(token) if token else None
    if not token or not user:
        raise HTTPException(401, "Invalid credentials or too many attempts. Try again in five minutes.")
    session_cookie(response, request, token)
    return {**user, "station": is_local(request)}


@router.get("/session")
def session(request: Request):
    user = store.identity(request.cookies.get(store.COOKIE, ""))
    return {**user, "station": is_local(request)} if user else None


def session_cookie(response: Response, request: Request, token: str) -> None:
    response.set_cookie(store.COOKIE, token, httponly=True, secure=request.url.scheme == "https", samesite="strict")


@router.post("/session/activity")
def activity(request: Request):
    token = request.cookies.get(store.COOKIE, "")
    if not store.renew_session(token):
        raise HTTPException(401, "Sign in to continue")
    return {"ok": True}


@router.post("/logout")
def logout(request: Request, response: Response, r: TestRunner = Depends(runner)):
    if token := request.cookies.get(store.COOKIE):
        with store.database(write=True) as db:
            row = db.execute("DELETE FROM sessions WHERE token = ? RETURNING account",
                             (store.digest(token),)).fetchone()
        if row and is_local(request):
            r.sign_out(row["account"])
    response.delete_cookie(store.COOKIE)
    return {"ok": True}


@router.post("/password")
def change_password(body: PasswordChange, request: Request, user=Depends(session_user)):
    token = request.cookies.get(store.COOKIE, "")
    if not store.change_password(user["id"], token, body.current_password, body.new_password):
        raise HTTPException(400, "The current password is incorrect or too many attempts were made. Try again in five minutes.")
    return {**user, "password_change_required": False, "station": is_local(request)}


@router.get("/accounts")
def accounts(user=Depends(account_manager)):
    with store.database() as db:
        return [dict(row) for row in db.execute("""
            SELECT id, role, active, password_change_required FROM accounts
            WHERE (? != 'supervisor' OR role = 'operator') ORDER BY id
        """, (user["role"],))]


@router.put("/accounts/{account}")
def update(account: str, body: AccountUpdate, user=Depends(account_manager)):
    try:
        account = store.set_account(user["id"], account, body.role, body.password, body.active,
                                    operator_only=user["role"] == "supervisor", temporary_password=True)
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    return {"ok": True, "id": account}


@router.delete("/accounts/{account}")
def delete_account(account: str, user=Depends(superadmin_user)):
    try:
        if not store.delete_account(user["id"], account):
            raise HTTPException(404, "Account not found")
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    return {"ok": True}


@router.get("/audit")
def audit(_=Depends(require_roles("quality", "maintenance", "admin"))):
    with store.database() as db:
        return [dict(row) for row in db.execute("SELECT * FROM audit ORDER BY number DESC LIMIT 200")]


@router.delete("/audit/{number}")
def delete_audit_entry(number: int, user=Depends(superadmin_user)):
    with store.database(write=True) as db:
        if not db.execute("SELECT 1 FROM audit WHERE number = ?", (number,)).fetchone():
            raise HTTPException(404, "Audit entry not found")
        store.audit(db, user["id"], "audit entry deleted", str(number))
        db.execute("DELETE FROM audit WHERE number = ?", (number,))
    return {"ok": True}

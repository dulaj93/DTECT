"""Local accounts, design revisions, production results and audit history."""
from __future__ import annotations

import json
import re
import secrets
import sqlite3
import time
from contextlib import contextmanager
from hashlib import sha256

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

from dtect import config
from dtect.storage import recipes

COOKIE = "dtect_session"
ROLES = ("operator", "supervisor", "engineer", "quality", "maintenance", "admin")
DESIGN_AUTHOR_ROLES = ("supervisor", "engineer", "admin")
DESIGN_ROLES = (*DESIGN_AUTHOR_ROLES, "quality")
SERVICE_ROLES = ("maintenance", "admin")
SESSION_SECONDS = 8 * 60 * 60
PASSWORD_MIN = 4
PASSWORD_MAX = 128
_PASSWORD = PasswordHasher()
_DUMMY = _PASSWORD.hash(secrets.token_hex(32))


@contextmanager
def database(*, write: bool = False):
    path = config.ROOT / "data" / "dtect.sqlite3"
    path.parent.mkdir(mode=0o750, parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    try:
        with db:
            if write:
                db.execute("BEGIN IMMEDIATE")
            yield db
    finally:
        db.close()


def initialize() -> None:
    with database() as db:
        (config.ROOT / "data" / "dtect.sqlite3").chmod(0o600)
        db.execute("PRAGMA journal_mode = WAL")
        db.executescript("""
            CREATE TABLE IF NOT EXISTS accounts (
                id TEXT PRIMARY KEY, password TEXT NOT NULL, role TEXT NOT NULL,
                active INTEGER NOT NULL DEFAULT 1,
                password_change_required INTEGER NOT NULL DEFAULT 0 CHECK (password_change_required IN (0, 1))
            );
            CREATE TABLE IF NOT EXISTS sessions (
                token TEXT PRIMARY KEY, account TEXT NOT NULL REFERENCES accounts(id),
                expires INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS login_failures (
                account TEXT PRIMARY KEY, failures INTEGER NOT NULL, since INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS designs (
                id TEXT NOT NULL, revision INTEGER NOT NULL, status TEXT NOT NULL,
                payload TEXT NOT NULL, author TEXT NOT NULL, modified INTEGER NOT NULL,
                reviewer TEXT, comment TEXT NOT NULL DEFAULT '',
                PRIMARY KEY (id, revision)
            );
            CREATE UNIQUE INDEX IF NOT EXISTS one_approved_design
                ON designs(id) WHERE status = 'approved';
            CREATE TABLE IF NOT EXISTS attempts (
                id TEXT PRIMARY KEY, day TEXT NOT NULL, payload TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS attempts_by_day ON attempts(day);
            CREATE INDEX IF NOT EXISTS attempts_by_order ON attempts(json_extract(payload, '$.order_ref'));
            CREATE TABLE IF NOT EXISTS audit (
                number INTEGER PRIMARY KEY, at INTEGER NOT NULL, actor TEXT NOT NULL,
                action TEXT NOT NULL, target TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY);
        """)
    with database(write=True) as db:
        if not any(row["name"] == "password_change_required" for row in db.execute("PRAGMA table_info(accounts)")):
            db.execute("""ALTER TABLE accounts ADD COLUMN password_change_required INTEGER NOT NULL DEFAULT 0
                          CHECK (password_change_required IN (0, 1))""")
        if not db.execute("SELECT 1 FROM metadata WHERE key = 'imported_recipes'").fetchone():
            for entry in recipes.list_recipes():
                if entry.get("error"):
                    continue
                recipe = recipes.load_recipe(entry["transformer_id"])
                db.execute("INSERT OR IGNORE INTO designs VALUES (?, 1, 'draft', ?, 'import', ?, NULL, '')",
                           (recipe.transformer_id, recipe.model_dump_json(), int(time.time())))
            db.execute("INSERT INTO metadata VALUES ('imported_recipes')")
        if not db.execute("SELECT 1 FROM metadata WHERE key = 'imported_legacy_attempts'").fetchone():
            from dtect.storage.results import import_legacy

            import_legacy(db)
            db.execute("INSERT INTO metadata VALUES ('imported_legacy_attempts')")


def audit(db, actor: str, action: str, target: str) -> None:
    db.execute("INSERT INTO audit(at, actor, action, target) VALUES (?, ?, ?, ?)",
               (int(time.time()), actor, action, target))


def record(actor: str, action: str, target: str) -> None:
    with database(write=True) as db:
        audit(db, actor, action, target)


def _hash_password(password: str) -> str:
    if not PASSWORD_MIN <= len(password) <= PASSWORD_MAX:
        raise ValueError(f"Passwords must have {PASSWORD_MIN} to {PASSWORD_MAX} characters")
    return _PASSWORD.hash(password)


def set_account(actor: str, account: str, role: str, password: str | None, active: bool = True,
                *, bootstrap: bool = False, operator_only: bool = False, temporary_password: bool = False) -> None:
    if not re.fullmatch(r"[a-z0-9_.-]{1,40}", account) or role not in ROLES:
        raise ValueError("Enter a valid account ID and role")
    hashed = _hash_password(password) if password is not None else None
    with database(write=True) as db:
        current = db.execute("SELECT role, active FROM accounts WHERE id = ?", (account,)).fetchone()
        if operator_only:
            supervisor = db.execute("SELECT 1 FROM accounts WHERE id = ? AND role = 'supervisor' AND active = 1 "
                                    "AND password_change_required = 0", (actor,)).fetchone()
            if (not supervisor or role != "operator" or not hashed
                    or (current is not None and (current["role"] != "operator" or active != bool(current["active"])))):
                raise PermissionError("Supervisors can create operator accounts and reset operator passwords.")
        if bootstrap and db.execute("SELECT 1 FROM accounts WHERE role = 'admin' AND active = 1").fetchone():
            raise ValueError("An active administrator already exists")
        if not bootstrap and actor == account:
            raise ValueError("Ask another administrator to change your account")
        if current is None:
            if not hashed or not active:
                raise ValueError("A new account requires a password and must be active")
            db.execute("INSERT INTO accounts VALUES (?, ?, ?, ?, ?)",
                       (account, hashed, role, active, temporary_password))
        else:
            if current["role"] == "admin" and current["active"] and (role != "admin" or not active):
                other = db.execute("SELECT 1 FROM accounts WHERE role = 'admin' AND active = 1 AND id != ?",
                                   (account,)).fetchone()
                if not other:
                    raise ValueError("Keep at least one active administrator")
            db.execute("""UPDATE accounts SET role = ?, active = ?, password = coalesce(?, password),
                          password_change_required = coalesce(?, password_change_required) WHERE id = ?""",
                       (role, active, hashed, temporary_password if hashed else None, account))
            db.execute("DELETE FROM sessions WHERE account = ?", (account,))
        if hashed:
            db.execute("DELETE FROM login_failures WHERE account = ?", (account,))
        action = "account created" if current is None else "password reset" if hashed else "account updated"
        audit(db, actor, action, account)


def _locked_out(db, account: str, now: int) -> bool:
    failure = db.execute("SELECT failures, since FROM login_failures WHERE account = ?", (account,)).fetchone()
    return bool(failure and failure["since"] > now - 300 and failure["failures"] >= 5)


def _record_failure(db, account: str, now: int) -> None:
    db.execute("""
        INSERT INTO login_failures VALUES (?, 1, ?)
        ON CONFLICT(account) DO UPDATE SET
        failures = CASE WHEN since <= ? THEN 1 ELSE failures + 1 END,
        since = CASE WHEN since <= ? THEN excluded.since ELSE since END
    """, (account, now, now - 300, now - 300))


def login(account: str, password: str) -> str | None:
    now = int(time.time())
    with database() as db:
        if _locked_out(db, account, now):
            return None
        row = db.execute("SELECT password, active FROM accounts WHERE id = ?", (account,)).fetchone()
    try:
        valid = _PASSWORD.verify(row["password"] if row else _DUMMY, password)
    except VerifyMismatchError:
        valid = False
    with database(write=True) as db:
        latest = db.execute("SELECT password, active FROM accounts WHERE id = ?", (account,)).fetchone()
        if _locked_out(db, account, now):
            return None
        if not valid or not row or not latest or not latest["active"] or latest["password"] != row["password"]:
            if latest:
                _record_failure(db, account, now)
            return None
        token = secrets.token_urlsafe(32)
        db.execute("DELETE FROM login_failures WHERE account = ?", (account,))
        db.execute("DELETE FROM sessions WHERE expires <= ?", (now,))
        db.execute("INSERT INTO sessions VALUES (?, ?, ?)", (digest(token), account, now + SESSION_SECONDS))
        audit(db, account, "signed in", account)
    return token


def digest(token: str) -> str:
    return sha256(token.encode()).hexdigest()


def change_password(account: str, token: str, current_password: str, new_password: str) -> bool:
    if current_password == new_password:
        raise ValueError("Choose a password different from your current password")
    now = int(time.time())
    key = digest(token)
    with database() as db:
        if _locked_out(db, account, now):
            return False
        row = db.execute("SELECT password FROM accounts WHERE id = ? AND active = 1", (account,)).fetchone()
    if not row:
        return False
    try:
        _PASSWORD.verify(row["password"], current_password)
    except VerifyMismatchError:
        with database(write=True) as db:
            _record_failure(db, account, now)
        return False

    hashed = _hash_password(new_password)
    with database(write=True) as db:
        if _locked_out(db, account, now):
            return False
        changed = db.execute("""
            UPDATE accounts SET password = ?, password_change_required = 0
            WHERE id = ? AND password = ? AND active = 1 AND EXISTS (
                SELECT 1 FROM sessions WHERE token = ? AND account = ? AND expires > ?
            )
        """, (hashed, account, row["password"], key, account, int(time.time())))
        if not changed.rowcount:
            return False
        db.execute("DELETE FROM sessions WHERE account = ? AND token != ?", (account, key))
        db.execute("DELETE FROM login_failures WHERE account = ?", (account,))
        audit(db, account, "password changed", account)
    return True


def identity(token: str) -> dict | None:
    if not token:
        return None
    with database() as db:
        row = db.execute("""
            SELECT a.id, a.role, a.password_change_required FROM accounts a JOIN sessions s ON a.id = s.account
            WHERE s.token = ? AND s.expires > ? AND a.active = 1
        """, (digest(token), int(time.time()))).fetchone()
        return {**dict(row), "password_change_required": bool(row["password_change_required"])} if row else None


def design(transformer_id: str, *, revision: int | None = None, approved: bool = False,
           author: str | None = None):
    with database() as db:
        return db.execute("""
            SELECT * FROM designs WHERE id = ? AND (? IS NULL OR revision = ?)
              AND (? = 0 OR status = 'approved')
              AND (? IS NULL OR author = ? OR status = 'approved')
            ORDER BY revision DESC LIMIT 1
        """, (transformer_id, revision, revision, approved, author, author)).fetchone()


def designs(*, approved: bool = False, author: str | None = None):
    with database() as db:
        return db.execute("""
            WITH visible AS (
                SELECT * FROM designs WHERE (? = 0 OR status = 'approved')
                  AND (? IS NULL OR author = ? OR status = 'approved')
            )
            SELECT * FROM visible AS d
              WHERE revision = (SELECT max(revision) FROM visible WHERE id = d.id)
            ORDER BY id
        """, (approved, author, author)).fetchall()


def save_design(recipe, actor: str, base: int | None, *, own_only: bool = False) -> int:
    with database(write=True) as db:
        old = db.execute("SELECT * FROM designs WHERE id = ? ORDER BY revision DESC LIMIT 1",
                         (recipe.transformer_id,)).fetchone()
        if (old["revision"] if old else None) != base:
            raise ValueError("This design changed. Reopen it before saving.")
        if own_only and old and old["author"] != actor:
            raise PermissionError("Supervisors can only edit designs they authored")
        if old and old["status"] == "review":
            raise ValueError("Quality must return this revision before it can be edited")
        revision = (base or 0) + 1
        if old and old["status"] == "draft":
            db.execute("UPDATE designs SET status = 'superseded' WHERE id = ? AND revision = ?",
                       (recipe.transformer_id, base))
        db.execute("INSERT INTO designs VALUES (?, ?, 'draft', ?, ?, ?, NULL, '')",
                   (recipe.transformer_id, revision, recipe.model_dump_json(), actor, int(time.time())))
        audit(db, actor, "design saved", f"{recipe.transformer_id}/{revision}")
        return revision


def transition(transformer_id: str, revision: int, action: str, actor: str, comment: str,
               *, own_only: bool = False) -> str:
    from dtect.domain.recipe import Recipe
    from dtect.domain.sequence import validate_recipe

    before, after = {"submit": ("draft", "review"), "approve": ("review", "approved"),
                     "return": ("review", "draft")}[action]
    with database(write=True) as db:
        target = f"{transformer_id}/{revision}"
        row = db.execute("SELECT * FROM designs WHERE id = ? AND revision = ?", (transformer_id, revision)).fetchone()
        if not row or row["status"] != before:
            raise ValueError("The design is no longer in the expected state")
        if own_only and row["author"] != actor:
            raise PermissionError("Supervisors can only submit designs they authored")
        if action != "submit" and row["author"] == actor:
            raise ValueError("Quality review requires a different account from the author")
        if action == "return" and not comment.strip():
            raise ValueError("Enter a reason for returning this revision")
        if action in ("submit", "approve"):
            issues = validate_recipe(Recipe.model_validate_json(row["payload"]))
            errors = [issue.message for issue in issues if issue.level == "error"]
            if errors:
                raise ValueError("Fix validation errors before progressing: " + ", ".join(errors[:3]))
        if action == "approve":
            db.execute("UPDATE designs SET status = 'superseded' WHERE id = ? AND status = 'approved'", (transformer_id,))
        db.execute("UPDATE designs SET status = ?, reviewer = ?, comment = ? WHERE id = ? AND revision = ?",
                   (after, actor if action != "submit" else None, comment, transformer_id, revision))
        audit(db, actor, f"design {action}", f"{target} · {comment}" if comment else target)
        return after

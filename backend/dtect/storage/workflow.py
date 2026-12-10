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
SUPERADMIN_ID = "t07254"
ADMIN_ROLES = ("admin", "superadmin")
ROLES = ("operator", "supervisor", "engineer", "quality", "maintenance", *ADMIN_ROLES)
DESIGN_AUTHOR_ROLES = ("supervisor", "engineer", *ADMIN_ROLES)
DESIGN_ROLES = (*DESIGN_AUTHOR_ROLES, "quality")
SERVICE_ROLES = ("maintenance", *ADMIN_ROLES)
SESSION_SECONDS = 15 * 60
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
            CREATE TABLE IF NOT EXISTS disabled_designs (id TEXT PRIMARY KEY);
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
        if not db.execute("SELECT 1 FROM metadata WHERE key = 'superadmin_provisioned'").fetchone():
            owner = resolve_account(db, SUPERADMIN_ID)
            if db.execute("UPDATE accounts SET role = 'superadmin' WHERE id = ?", (owner,)).rowcount:
                audit(db, "local setup", "superadmin assigned", owner)
            db.execute("DELETE FROM sessions")
            db.execute("INSERT INTO metadata VALUES ('superadmin_provisioned')")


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


def account_id(value: str) -> str:
    account = value.strip().lower()
    if re.fullmatch(r"t[0-9]{1,5}", account):
        return "t" + account[1:].zfill(5)
    return account


def resolve_account(db, value: str) -> str:
    """Resolve aliases while keeping existing IDs used by designs and results."""
    canonical = account_id(value)
    if not re.fullmatch(r"t[0-9]{5}", canonical):
        return canonical
    digits = canonical[1:].lstrip("0") or "0"
    variants = ["t" + digits.zfill(width) for width in range(len(digits), 6)]
    placeholders = ", ".join("?" for _ in variants)
    exact = value.strip().lower()
    row = db.execute(f"""SELECT id FROM accounts WHERE id IN ({placeholders})
                       ORDER BY role = 'superadmin' DESC, id = ? DESC, length(id) DESC LIMIT 1""",
                     (*variants, exact)).fetchone()
    return row["id"] if row else canonical


def set_account(actor: str, account: str, role: str, password: str | None, active: bool = True,
                *, bootstrap: bool = False, operator_only: bool = False, temporary_password: bool = False) -> str:
    normalized = account_id(account)
    if not re.fullmatch(r"[a-z0-9_.-]{1,40}", normalized) or role not in ROLES:
        raise ValueError("Enter a valid account ID and role")
    if role == "superadmin" or normalized == SUPERADMIN_ID:
        if not (bootstrap and role == "superadmin" and normalized == SUPERADMIN_ID and active and password):
            raise PermissionError("Manage the superadmin password from local setup or Change password")
    hashed = _hash_password(password) if password is not None else None
    with database(write=True) as db:
        account = resolve_account(db, account)
        current = db.execute("SELECT role, active FROM accounts WHERE id = ?", (account,)).fetchone()
        if operator_only:
            supervisor = db.execute("SELECT 1 FROM accounts WHERE id = ? AND role = 'supervisor' AND active = 1 "
                                    "AND password_change_required = 0", (actor,)).fetchone()
            if not supervisor or role != "operator" or (current is not None and current["role"] != "operator"):
                raise PermissionError("Supervisors can manage operator accounts only")
        if bootstrap and role == "admin" and db.execute(
            "SELECT 1 FROM accounts WHERE role IN ('admin', 'superadmin') AND active = 1"
        ).fetchone():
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
                other = db.execute("SELECT 1 FROM accounts WHERE role IN ('admin', 'superadmin') AND active = 1 AND id != ?",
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
        return account


def delete_account(actor: str, account: str) -> bool:
    if account_id(account) == SUPERADMIN_ID:
        raise PermissionError("The superadmin account is required for recovery")
    with database(write=True) as db:
        account = resolve_account(db, account)
        db.execute("DELETE FROM sessions WHERE account = ?", (account,))
        db.execute("DELETE FROM login_failures WHERE account = ?", (account,))
        if not db.execute("DELETE FROM accounts WHERE id = ?", (account,)).rowcount:
            return False
        audit(db, actor, "account deleted", account)
        return True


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
        account = resolve_account(db, account)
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


def renew_session(token: str) -> bool:
    if not token:
        return False
    with database(write=True) as db:
        now = int(time.time())
        return bool(db.execute("""UPDATE sessions SET expires = ? WHERE token = ? AND expires > ?
                               AND account IN (SELECT id FROM accounts WHERE active = 1)""",
                               (now + SESSION_SECONDS, digest(token), now)).rowcount)


def set_design_enabled(transformer_id: str, enabled: bool, actor: str) -> bool:
    with database(write=True) as db:
        if not db.execute("SELECT 1 FROM designs WHERE id = ?", (transformer_id,)).fetchone():
            return False
        if enabled:
            changed = db.execute("DELETE FROM disabled_designs WHERE id = ?", (transformer_id,)).rowcount
        else:
            changed = db.execute("INSERT OR IGNORE INTO disabled_designs VALUES (?)", (transformer_id,)).rowcount
        if changed:
            audit(db, actor, "design enabled" if enabled else "design disabled", transformer_id)
        return True


def delete_design(transformer_id: str, actor: str) -> bool:
    with database(write=True) as db:
        if not db.execute("DELETE FROM designs WHERE id = ?", (transformer_id,)).rowcount:
            return False
        db.execute("DELETE FROM disabled_designs WHERE id = ?", (transformer_id,))
        audit(db, actor, "design deleted", transformer_id)
        return True


def design(transformer_id: str, *, revision: int | None = None, approved: bool = False,
           author: str | None = None):
    with database() as db:
        return db.execute("""
            SELECT *, EXISTS(SELECT 1 FROM disabled_designs WHERE disabled_designs.id = designs.id) AS disabled
            FROM designs WHERE id = ? AND (? IS NULL OR revision = ?)
              AND (? = 0 OR (status = 'approved' AND NOT EXISTS (SELECT 1 FROM disabled_designs WHERE id = designs.id)))
              AND (? IS NULL OR author = ? OR status = 'approved')
            ORDER BY revision DESC LIMIT 1
        """, (transformer_id, revision, revision, approved, author, author)).fetchone()


def designs(*, approved: bool = False, author: str | None = None):
    with database() as db:
        return db.execute("""
            WITH visible AS (
                SELECT *, EXISTS(SELECT 1 FROM disabled_designs WHERE disabled_designs.id = designs.id) AS disabled
                FROM designs WHERE (? = 0 OR (status = 'approved'
                    AND NOT EXISTS (SELECT 1 FROM disabled_designs WHERE disabled_designs.id = designs.id)))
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

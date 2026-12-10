"""Portable D-TECT data recovery copies."""
from __future__ import annotations

import errno
import json
import os
import re
import shutil
import sqlite3
import tempfile
from contextlib import closing, contextmanager
from datetime import date, datetime
from pathlib import Path, PureWindowsPath

from dtect import config
from dtect.domain.recipe import Recipe
from dtect.storage import windows_backup, workflow

APP_ID = int.from_bytes(b"DTBK", "big")
FORMAT = 3
MAX_UPLOAD_BYTES = 1024**3
TABLES = {
    "accounts": "id, password, role, active, password_change_required",
    "designs": "id, revision, status, payload, author, modified, reviewer, comment",
    "disabled_designs": "id",
    "attempts": "id, day, payload",
    "audit": "number, at, actor, action, target",
}
NAME = re.compile(r"dtect-(?:daily|manual|recovery)-[0-9T_.-]+\.sqlite3")
DEFAULT_MOUNT = Path("/mnt/dtect-backups")


def mount_path() -> Path:
    settings = config.CONFIG_DIR / "backup-mount.txt"
    return Path(settings.read_text(encoding="utf-8").strip()) if settings.is_file() else DEFAULT_MOUNT


def mounted_folder() -> Path:
    mount = mount_path()
    if not mount.is_absolute() or mount == Path(mount.anchor) or not mount.is_mount():
        raise ValueError(f"Backup storage is unavailable. Mount it at {mount}.")
    folder = mount / "D-TECT"
    if folder.is_symlink():
        raise ValueError("The D-TECT backup folder must be on the mounted device.")
    return folder


def set_destination(destination: windows_backup.Destination) -> None:
    with windows_backup.connect(destination) as share:
        share.verify()
    path = windows_backup.settings_path()
    with temporary_file(path.parent) as temp:
        with temp.open("w", encoding="utf-8") as handle:
            data = destination.public()
            data["password"] = destination.password.get_secret_value()
            json.dump(data, handle)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)


def recovery_folder() -> Path:
    return config.ROOT / "data" / "recovery"


@contextmanager
def temporary_file(folder: Path, *, suffix: str = ".tmp"):
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    descriptor, filename = tempfile.mkstemp(dir=folder, prefix=".dtect-", suffix=suffix)
    os.close(descriptor)
    path = Path(filename)
    try:
        yield path
    finally:
        path.unlink(missing_ok=True)


def snapshot(path: Path) -> None:
    """Copy committed state, even while the station is writing results in WAL mode."""
    with workflow.database() as source, closing(sqlite3.connect(path)) as target:
        source.backup(target, pages=256)
        target.execute("PRAGMA journal_mode = DELETE")
        target.execute("PRAGMA secure_delete = ON")
        if not target.execute("SELECT 1 FROM accounts WHERE role IN ('admin', 'superadmin') AND active = 1").fetchone():
            raise ValueError("Create an administrator before making a recovery copy.")
        with target:
            target.execute("DELETE FROM sessions")
            target.execute("DELETE FROM login_failures")
            # Older SQLite versions reject JSON expression indexes when validating an untrusted backup.
            target.execute("DROP INDEX IF EXISTS attempts_by_order")
            target.execute(f"PRAGMA application_id = {APP_ID}")
            target.execute(f"PRAGMA user_version = {FORMAT}")
        if target.execute("PRAGMA integrity_check").fetchone() != ("ok",):
            raise ValueError("The backup failed its integrity check.")
    with path.open("rb+") as handle:
        os.fsync(handle.fileno())


def _publish(folder: Path, name: str, *, external: bool = False) -> Path:
    with temporary_file(folder) as temp:
        if external:
            # Build and validate SQLite locally. An SMB share only receives finished bytes.
            with temporary_file(config.ROOT / "data") as local:
                snapshot(local)
                with local.open("rb") as source, temp.open("wb") as target:
                    shutil.copyfileobj(source, target, length=1024 * 1024)
                    target.flush()
                    os.fsync(target.fileno())
            if mounted_folder() != folder:
                raise ValueError("The backup destination changed while the copy was being written.")
        else:
            snapshot(temp)
        final = folder / name
        os.replace(temp, final)
        if os.name == "posix":
            descriptor = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(descriptor)
            except OSError as exc:
                if not external or exc.errno not in (errno.EINVAL, errno.EOPNOTSUPP):
                    raise
            finally:
                os.close(descriptor)
        return final


def stamp() -> str:
    return datetime.now().strftime("%Y-%m-%dT%H%M%S.%f")


def _status_path() -> Path:
    return config.ROOT / "data" / "backup-status.json"


def _daily_status(location: str | None, error: str | None) -> None:
    status = _status_path()
    with temporary_file(status.parent) as temp:
        temp.write_text(json.dumps({"at": datetime.now().isoformat(timespec="seconds"),
                                    "mount": location, "error": error}), encoding="utf-8")
        os.replace(temp, status)


def _publish_windows(share: windows_backup.Share, name: str) -> PureWindowsPath:
    with temporary_file(config.ROOT / "data") as local:
        snapshot(local)
        with local.open("rb") as source:
            return share.publish(source, name)


def daily() -> Path | PureWindowsPath:
    """Keep one successful snapshot per calendar day and retry on later timer ticks."""
    location = None
    try:
        filename = f"dtect-daily-{date.today()}.sqlite3"
        destination = windows_backup.load()
        if destination is None:
            location = str(mount_path())
            folder = mounted_folder()
            path = folder / filename
            if not path.is_file() or path.is_symlink():
                path = _publish(folder, filename, external=True)
        else:
            location = str(destination.folder)
            with windows_backup.connect(destination) as share:
                share.ensure_folder()
                path = share.folder / filename
                if not share.has_file(filename):
                    try:
                        path = _publish_windows(share, filename)
                    except FileExistsError:
                        if not share.has_file(filename):
                            raise
    except (OSError, ValueError, sqlite3.Error) as exc:
        _daily_status(location, str(exc))
        raise
    _daily_status(location, None)
    return path


def manual() -> Path | PureWindowsPath:
    name = f"dtect-manual-{stamp()}.sqlite3"
    destination = windows_backup.load()
    if destination is None:
        return _publish(mounted_folder(), name, external=True)
    with windows_backup.connect(destination) as share:
        share.ensure_folder()
        return _publish_windows(share, name)


def files(folder: Path) -> list[dict]:
    if not folder.is_dir():
        return []
    entries = []
    for path in folder.glob("dtect-*.sqlite3"):
        if NAME.fullmatch(path.name) and not path.is_symlink():
            try:
                stat = path.stat()
            except FileNotFoundError:
                continue
            entries.append({"name": path.name, "size": stat.st_size, "at": stat.st_mtime})
    return sorted(entries, key=lambda entry: entry["at"], reverse=True)


def status() -> dict:
    location = str(DEFAULT_MOUNT)
    try:
        destination = windows_backup.load()
        if destination is None:
            location = str(mount_path())
            external = files(mounted_folder())
        else:
            location = str(destination.folder)
            with windows_backup.connect(destination) as share:
                external = share.files(NAME)
        mounted = True
    except (OSError, ValueError):
        external, mounted = [], False
    try:
        last_check = json.loads(_status_path().read_text(encoding="utf-8"))
        if not isinstance(last_check, dict) or last_check.get("mount", location) not in (location, None):
            last_check = None
    except (ValueError, OSError):
        last_check = None
    return {"mount": location, "mounted": mounted, "external": external,
            "recovery": files(recovery_folder()), "daily": last_check}


def saved_file(location: str, name: str) -> Path:
    if not NAME.fullmatch(name):
        raise FileNotFoundError(name)
    folder = mounted_folder() if location == "external" else recovery_folder()
    path = folder / name
    if path.is_symlink() or not path.is_file():
        raise FileNotFoundError(name)
    return path


def copy_saved(location: str, name: str, target: Path) -> None:
    destination = windows_backup.load() if location == "external" else None
    if destination is None:
        shutil.copyfile(saved_file(location, name), target)
    else:
        copy_windows_saved(destination, name, target)


def delete_saved(location: str, name: str) -> None:
    if not NAME.fullmatch(name):
        raise FileNotFoundError(name)
    destination = windows_backup.load() if location == "external" else None
    if destination is None:
        saved_file(location, name).unlink()
    else:
        with windows_backup.connect(destination) as share:
            share.remove(name)


def copy_windows_saved(destination: windows_backup.Destination, name: str, target: Path) -> None:
    if not NAME.fullmatch(name):
        raise FileNotFoundError(name)
    with windows_backup.connect(destination) as share, share.read(name) as source, target.open("wb") as handle:
        shutil.copyfileobj(source, handle, length=1024 * 1024)


def _validate(src: sqlite3.Connection) -> int:
    src.execute("PRAGMA trusted_schema = OFF")
    version = src.execute("PRAGMA user_version").fetchone()[0]
    if (src.execute("PRAGMA application_id").fetchone() != (APP_ID,)
            or version not in (1, 2, FORMAT)
            or src.execute("PRAGMA integrity_check").fetchone() != ("ok",)):
        raise ValueError("Choose a valid D-TECT recovery file created by this backup feature.")
    tables = {row[1] for row in src.execute("PRAGMA table_list") if row[0] == "main" and row[2] == "table"}
    required = TABLES.keys() if version == FORMAT else TABLES.keys() - {"disabled_designs"}
    if not required <= tables:
        raise ValueError("The recovery file is missing D-TECT data.")
    admins = 0
    columns = "id, password, role, active, 0" if version == 1 else TABLES["accounts"]
    owners = 0
    for account, hashed, role, active, change_required in src.execute(f"SELECT {columns} FROM accounts"):
        if (not isinstance(account, str) or not re.fullmatch(r"[a-z0-9_.-]{1,40}", account)
                or not isinstance(hashed, str) or not hashed.startswith("$argon2id$")
                or role not in workflow.ROLES or active not in (0, 1) or change_required not in (0, 1)):
            raise ValueError("The recovery file has an invalid user account.")
        if role == "superadmin":
            owners += 1
            if owners > 1 or workflow.account_id(account) != workflow.SUPERADMIN_ID:
                raise ValueError("The recovery file has an invalid superadmin account.")
        admins += role in workflow.ADMIN_ROLES and active == 1
    if not admins:
        raise ValueError("The recovery file must contain an active administrator.")
    for design_id, revision, state, payload in src.execute("SELECT id, revision, status, payload FROM designs"):
        if (not isinstance(revision, int) or revision < 1 or state not in ("draft", "review", "approved", "superseded")
                or Recipe.model_validate_json(payload).transformer_id != design_id):
            raise ValueError("The recovery file has an invalid design revision.")
    if version == FORMAT and src.execute("""SELECT 1 FROM disabled_designs AS d
        WHERE d.id IS NULL OR NOT EXISTS (SELECT 1 FROM designs WHERE id = d.id)""").fetchone():
        raise ValueError("The recovery file has an invalid disabled design.")
    for result_id, day, payload in src.execute("SELECT id, day, payload FROM attempts"):
        result = json.loads(payload)
        if (not isinstance(result, dict) or not isinstance(result.get("steps"), list)
                or not isinstance(result_id, str) or not isinstance(day, str)
                or not result_id.startswith(day + "/") or result.get("result_id") != result_id):
            raise ValueError("The recovery file has an invalid test attempt.")
    return version


def restore(path: Path, actor: str, label: str) -> Path:
    """Replace data in one transaction using this installation's trusted schema."""
    try:
        with closing(sqlite3.connect(path.absolute().as_uri() + "?mode=ro&immutable=1", uri=True)) as src:
            version = _validate(src)
            with workflow.database(write=True) as live:
                owner = live.execute("SELECT * FROM accounts WHERE role = 'superadmin'").fetchone()
                incoming_owner = src.execute("SELECT 1 FROM accounts WHERE role = 'superadmin'").fetchone()
                if (owner or incoming_owner) and (not owner or actor != owner["id"]):
                    raise PermissionError("Only the station superadmin can replace data from a backup.")
                recovery = _publish(recovery_folder(), f"dtect-recovery-{stamp()}.sqlite3")
                live.execute("DELETE FROM sessions")
                live.execute("DELETE FROM login_failures")
                for table, columns in TABLES.items():
                    live.execute(f"DELETE FROM {table}")
                    if table == "disabled_designs" and version < FORMAT:
                        continue
                    placeholders = ", ".join("?" for _ in columns.split(","))
                    source_columns = "id, password, role, active, 0" if table == "accounts" and version == 1 else columns
                    rows = src.execute(f"SELECT {source_columns} FROM {table}")
                    if table == "accounts" and owner:
                        live.execute(f"INSERT INTO accounts ({columns}) VALUES ({placeholders})", tuple(owner))
                        rows = (row for row in rows if workflow.account_id(row[0]) != workflow.SUPERADMIN_ID)
                    live.executemany(f"INSERT INTO {table} ({columns}) VALUES ({placeholders})", rows)
                workflow.audit(live, actor, "backup restored", label)
            return recovery
    except (sqlite3.Error, TypeError) as exc:
        raise ValueError("The recovery file could not be applied. Current data was kept.") from exc

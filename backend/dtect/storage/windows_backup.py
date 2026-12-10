"""Station-local Windows backup credentials and access to a dedicated SMB share."""
from __future__ import annotations

import errno
import re
import shutil
import stat
from contextlib import contextmanager, suppress
from io import BytesIO
from pathlib import Path, PureWindowsPath
from typing import BinaryIO
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError, field_validator

from dtect import config

REPARSE_POINT = 0x400


class Destination(BaseModel):
    model_config = ConfigDict(extra="forbid")

    host: str = Field(min_length=1, max_length=253)
    share: str = Field(min_length=1, max_length=80)
    domain: str = Field(default="", max_length=255)
    username: str = Field(min_length=1, max_length=255)
    password: SecretStr = Field(min_length=1, max_length=1024)

    @field_validator("host", "share", "domain", "username", mode="before")
    @classmethod
    def trim(cls, value):
        return value.strip() if isinstance(value, str) else value

    @field_validator("host")
    @classmethod
    def host_name(cls, value: str) -> str:
        label = r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?"
        if not re.fullmatch(rf"{label}(?:\.{label})*", value):
            raise ValueError("Enter a Windows hostname or IPv4 address.")
        return value

    @field_validator("share")
    @classmethod
    def share_name(cls, value: str) -> str:
        if value.endswith(".") or re.search(r'[\\/:*?"<>|\[\];=+,\x00-\x1f]', value):
            raise ValueError("Enter the Windows share name.")
        return value

    @field_validator("domain", "username")
    @classmethod
    def account_part(cls, value: str) -> str:
        if re.search(r"[\\/\x00-\x1f]", value):
            raise ValueError("Enter the domain and username in separate fields.")
        return value

    @property
    def folder(self) -> PureWindowsPath:
        return PureWindowsPath(f"\\\\{self.host}\\{self.share}\\D-TECT")

    def public(self) -> dict:
        return self.model_dump(exclude={"password"})


def settings_path() -> Path:
    return config.ROOT / "data" / "windows-backup.json"


def load() -> Destination | None:
    try:
        return Destination.model_validate_json(settings_path().read_bytes())
    except FileNotFoundError:
        return None
    except ValidationError:
        raise OSError("Windows backup settings could not be read. Save the destination again.") from None


class ShareError(OSError):
    pass


@contextmanager
def connect(destination: Destination):
    try:
        import smbclient
        from smbprotocol.exceptions import SMBAuthenticationError, SMBException
        from smbprotocol.header import NtStatus
    except ImportError:
        raise ShareError("Install the D-TECT backend requirements on the station to enable Windows backups.") from None

    # Each operation gets a fresh connection so a password change can never reuse an old session.
    smbclient.ClientConfig(skip_dfs=True)
    cache = {}
    identity = f"{destination.domain}\\{destination.username}" if destination.domain else destination.username
    options = {
        "username": identity,
        "password": destination.password.get_secret_value(),
        "connection_timeout": 10,
        "connection_cache": cache,
    }
    try:
        yield Share(destination.folder, smbclient, options)
    except SMBAuthenticationError:
        raise ShareError("Windows sign-in failed. Check the domain, username, and password.") from None
    except OSError as exc:
        if getattr(exc, "ntstatus", None) == NtStatus.STATUS_ACCESS_DENIED or exc.errno in (errno.EACCES, errno.EPERM):
            raise ShareError("Check that the Windows account can read and modify the shared backup folder.") from None
        if exc.errno == errno.ENOENT and not isinstance(exc, FileNotFoundError):
            raise FileNotFoundError() from None
        if exc.errno == errno.EEXIST and not isinstance(exc, FileExistsError):
            raise FileExistsError() from None
        if isinstance(exc, (FileNotFoundError, FileExistsError, ShareError)):
            raise
        raise ShareError("Windows backup storage is unavailable. Check the server, share name, and network.") from None
    except (SMBException, ValueError):
        raise ShareError("Windows backup storage is unavailable. Check the server, share name, and network.") from None
    finally:
        smbclient.reset_connection_cache(fail_on_error=False, connection_cache=cache)


class Share:
    def __init__(self, folder: PureWindowsPath, client, options: dict):
        self.folder = folder
        self.client = client
        self.options = options

    def ensure_folder(self) -> None:
        try:
            self.check_folder()
        except OSError as exc:
            if exc.errno != errno.ENOENT:
                raise
            self.client.makedirs(str(self.folder), exist_ok=True, **self.options)
            self.check_folder()

    def check_folder(self) -> None:
        info = self.client.lstat(str(self.folder), **self.options)
        if not stat.S_ISDIR(info.st_mode) or info.st_file_attributes & REPARSE_POINT:
            raise ShareError("The D-TECT backup folder must be a regular directory on the Windows share.")

    def files(self, pattern: re.Pattern) -> list[dict]:
        self.check_folder()
        entries = []
        for entry in self.client.scandir(str(self.folder), **self.options):
            if pattern.fullmatch(entry.name):
                info = entry.stat(follow_symlinks=False)
                if stat.S_ISREG(info.st_mode) and not info.st_file_attributes & REPARSE_POINT:
                    entries.append({"name": entry.name, "size": info.st_size, "at": info.st_mtime})
        return sorted(entries, key=lambda entry: entry["at"], reverse=True)

    def has_file(self, name: str) -> bool:
        try:
            info = self.client.lstat(str(self.folder / name), **self.options)
        except OSError as exc:
            if exc.errno == errno.ENOENT:
                return False
            raise
        return stat.S_ISREG(info.st_mode) and not info.st_file_attributes & REPARSE_POINT

    @contextmanager
    def read(self, name: str):
        self.check_folder()
        if not self.has_file(name):
            raise FileNotFoundError(name)
        with self.client.open_file(str(self.folder / name), "rb", **self.options) as handle:
            yield handle

    def remove(self, name: str) -> None:
        self.check_folder()
        if not self.has_file(name):
            raise FileNotFoundError(name)
        self.client.remove(str(self.folder / name), **self.options)

    def publish(self, source: BinaryIO, name: str) -> PureWindowsPath:
        final = self.folder / name
        staging = str(self.folder / f".dtect-{uuid4().hex}.tmp")
        created = False
        try:
            with self.client.open_file(staging, "xb", **self.options) as target:
                created = True
                shutil.copyfileobj(source, target, length=1024 * 1024)
                target.flush()
                target.raw.flush()
            self.client.rename(staging, str(final), **self.options)
        except Exception:
            if created:
                with suppress(Exception):
                    self.client.remove(staging, **self.options)
            raise
        return final

    def verify(self) -> None:
        self.ensure_folder()
        self.client.listdir(str(self.folder), **self.options)
        payload = b"D-TECT share write test"
        name = f".dtect-test-{uuid4().hex}.tmp"
        self.publish(BytesIO(payload), name)
        try:
            with self.read(name) as handle:
                if handle.read(len(payload) + 1) != payload:
                    raise ShareError("Windows did not return the test data that D-TECT wrote.")
        finally:
            self.client.remove(str(self.folder / name), **self.options)

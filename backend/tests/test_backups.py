import json
import sqlite3
from contextlib import closing
from pathlib import PureWindowsPath
from types import SimpleNamespace

import pytest
import smbclient
from fastapi.testclient import TestClient
from smbprotocol.exceptions import SMBAuthenticationError

from dtect import config
from dtect.domain.sequence import auto_assign_relays
from dtect.main import app
from dtect.storage import backups, results, windows_backup, workflow
from tests.test_sequence import make_recipe

PASSWORD = "recovery-test-password"


@pytest.fixture
def station(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "ROOT", tmp_path)
    monkeypatch.setattr(config, "CONFIG_DIR", tmp_path / "config")
    monkeypatch.setattr(config, "RECIPES_DIR", tmp_path / "recipes")
    monkeypatch.setattr(config, "RESULTS_DIR", tmp_path / "data" / "results")
    monkeypatch.setattr(config, "_settings", config.Settings(hardware={"simulate": True}))
    legacy = config.RESULTS_DIR / "2024-01-02" / "120000_historical.json"
    legacy.parent.mkdir(parents=True)
    legacy.write_text(json.dumps({"serial": "historical", "started_at": "2024-01-02T12:00:00", "steps": []}))
    workflow.initialize()
    for account, role in (("admin", "admin"), ("tech", "maintenance"), ("op", "operator")):
        workflow.set_account("test", account, role, PASSWORD)
    return tmp_path


def sign_in(client, account, password=PASSWORD):
    return client.post("/api/login", json={"id": account, "password": password})


def attempt(serial, order_ref=None):
    return results.save_result({"started_at": "2025-01-01T07:00:00", "transformer_id": "test",
                                "serial": serial, "order_ref": order_ref, "verdict": "PASS", "steps": []})


def test_maintenance_can_download_and_restore_full_station(station):
    recipe = auto_assign_relays(make_recipe())
    revision = workflow.save_design(recipe, "engineer", None)
    original = attempt("original", "ORDER-RECOVERY")
    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        assert sign_in(client, "op").status_code == 200
        assert client.get("/api/backups").status_code == 403
        assert client.get("/api/backups/download").status_code == 403
        assert client.post("/api/backups/restore?confirm=replace").status_code == 403

        assert sign_in(client, "tech").status_code == 200
        downloaded = client.get("/api/backups/download")
        assert downloaded.status_code == 200 and downloaded.content.startswith(b"SQLite format 3")
        assert "attachment" in downloaded.headers["content-disposition"]
        snapshot = station / "snapshot.sqlite3"
        snapshot.write_bytes(downloaded.content)
        with closing(sqlite3.connect(snapshot)) as db:
            assert db.execute("SELECT count(*) FROM sessions").fetchone() == (0,)

        changed_password = "changed-operator-password"
        workflow.set_account("admin", "op", "operator", changed_password)
        newer = attempt("newer")
        workflow.save_design(recipe, "engineer", revision)
        headers = {"Content-Type": "application/octet-stream"}
        assert client.post("/api/backups/restore", content=downloaded.content, headers=headers).status_code == 422
        invalid = client.post("/api/backups/restore?confirm=replace", content=b"damaged", headers=headers)
        assert invalid.status_code == 400
        assert results.load_result(newer)["serial"] == "newer"
        assert client.get("/api/session").json()["id"] == "tech"

        runner = client.app.state.runner
        runner.state = "confirm"
        try:
            rejected = client.post("/api/backups/restore?confirm=replace", content=downloaded.content, headers=headers)
            assert rejected.status_code == 400
        finally:
            runner.state = "idle"

        restored = client.post("/api/backups/restore?confirm=replace", content=downloaded.content, headers=headers)
        assert restored.status_code == 200, restored.text
        assert client.get("/api/session").json() is None
        assert results.load_result(original)["serial"] == "original"
        assert results.list_results(order_ref="ORDER-RECOVERY")[0]["result_id"] == original
        assert results.load_result("2024-01-02/120000_historical")["serial"] == "historical"
        with pytest.raises(KeyError):
            results.load_result(newer)
        assert workflow.design(recipe.transformer_id)["revision"] == revision
        assert sign_in(client, "op", changed_password).status_code == 401
        assert sign_in(client, "op").status_code == 200
        assert sign_in(client, "tech").status_code == 200
        name = restored.json()["recovery"]
        rescue = client.get(f"/api/backups/files/recovery/{name}")
        assert rescue.status_code == 200
        undo = client.post(f"/api/backups/restore/recovery/{name}?confirm=replace")
        assert undo.status_code == 200, undo.text
        assert results.load_result(newer)["serial"] == "newer"
        assert workflow.design(recipe.transformer_id)["revision"] == revision + 1


def test_daily_retries_without_writing_to_an_unmounted_folder(station, monkeypatch):
    destination = station / "test-mount"
    config.CONFIG_DIR.mkdir()
    (config.CONFIG_DIR / "backup-mount.txt").write_text(str(destination))
    with pytest.raises(ValueError, match="unavailable"):
        backups.daily()
    assert not destination.exists()
    assert backups.status()["daily"]["error"]

    folder = destination / "D-TECT"
    monkeypatch.setattr(backups, "mounted_folder", lambda: folder)
    first = backups.daily()
    assert first.is_file() and backups.status()["daily"]["error"] is None
    original = first.read_bytes()
    attempt("later")
    assert backups.daily() == first
    assert first.read_bytes() == original
    manual = backups.manual()
    assert manual.is_file() and manual != first
    assert {entry["name"] for entry in backups.status()["external"]} == {first.name, manual.name}


def test_admin_can_replace_a_verified_windows_destination(station, monkeypatch):
    test_password = "test-share-password"
    production_password = "production-share-password"
    credentials = {
        "test-pc": ("TOROID\\test-user", test_password),
        "production-pc": ("FACTORY\\backup-user", production_password),
    }
    for host in credentials:
        (station / host / "DTECT").mkdir(parents=True)

    def local(path, username, password, **_):
        remote = PureWindowsPath(path)
        host, share = remote.drive.lstrip("\\").split("\\")
        if credentials[host] != (username, password):
            raise SMBAuthenticationError("Windows rejected the credentials")
        return station.joinpath(host, share, *remote.parts[1:])

    def details(entry, follow_symlinks=False):
        info = entry.stat(follow_symlinks=follow_symlinks)
        return SimpleNamespace(st_mode=info.st_mode, st_mtime=info.st_mtime,
                               st_size=info.st_size, st_file_attributes=0)

    monkeypatch.setattr(smbclient, "makedirs", lambda path, exist_ok, **opts: local(path, **opts).mkdir(exist_ok=exist_ok))
    monkeypatch.setattr(smbclient, "lstat", lambda path, **opts: details(local(path, **opts)))
    monkeypatch.setattr(smbclient, "listdir", lambda path, **opts: list(local(path, **opts).iterdir()))
    monkeypatch.setattr(smbclient, "open_file", lambda path, mode, **opts: local(path, **opts).open(mode))
    monkeypatch.setattr(smbclient, "rename", lambda src, dst, **opts: local(src, **opts).rename(local(dst, **opts)))
    monkeypatch.setattr(smbclient, "remove", lambda path, **opts: local(path, **opts).unlink())
    monkeypatch.setattr(smbclient, "scandir", lambda path, **opts: (
        SimpleNamespace(name=entry.name, stat=lambda follow_symlinks, entry=entry: details(entry, follow_symlinks))
        for entry in local(path, **opts).iterdir()
    ))

    endpoint = "/api/backups/destination"
    test = {"host": "test-pc", "share": "DTECT", "domain": "TOROID", "username": "test-user", "password": test_password}
    production = {"host": "production-pc", "share": "DTECT", "domain": "FACTORY", "username": "backup-user",
                  "password": production_password}
    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        assert sign_in(client, "tech").status_code == 200
        assert client.get(endpoint).status_code == 403
        assert client.put(endpoint, json=test).status_code == 403

        assert sign_in(client, "admin").status_code == 200
        assert client.put(endpoint, json={**test, "password": [test_password]}).status_code == 422
        saved = client.put(endpoint, json=test)
        assert saved.status_code == 200, saved.text
        assert "password" not in saved.json()
        assert client.get(endpoint).json() == saved.json()
        assert windows_backup.settings_path().stat().st_mode & 0o777 == 0o600
        test_folder = station / "test-pc" / "DTECT" / "D-TECT"
        assert list(test_folder.iterdir()) == []

        rejected = client.put(endpoint, json={**production, "password": "wrong-password"})
        assert rejected.status_code == 503
        assert "wrong-password" not in rejected.text
        assert client.get(endpoint).json()["host"] == "test-pc"

        first = client.post("/api/backups/save").json()["name"]
        assert (test_folder / first).is_file()
        assert client.put(endpoint, json=production).status_code == 200
        daily = backups.daily().name
        assert backups.daily().name == daily

        assert sign_in(client, "tech").status_code == 200
        status = client.get("/api/backups").json()
        assert status["mounted"]
        assert [copy["name"] for copy in status["external"]] == [daily]
        downloaded = client.get(f"/api/backups/files/external/{daily}")
        assert downloaded.status_code == 200 and downloaded.content.startswith(b"SQLite format 3")
        restored = client.post(f"/api/backups/restore/external/{daily}?confirm=replace")
        assert restored.status_code == 200, restored.text
        assert windows_backup.load().host == "production-pc"


def test_restore_that_fails_during_replacement_rolls_back(station):
    old = attempt("before-backup")
    path = station / "backup.sqlite3"
    backups.snapshot(path)
    newer = attempt("after-backup")
    token = workflow.login("tech", PASSWORD)
    with closing(sqlite3.connect(path)) as source, source:
        source.execute("CREATE TABLE altered AS SELECT * FROM audit")
        source.execute("INSERT INTO altered SELECT * FROM audit LIMIT 1")
        source.execute("DROP TABLE audit")
        source.execute("ALTER TABLE altered RENAME TO audit")

    with pytest.raises(ValueError, match="Current data was kept"):
        backups.restore(path, "tech", "constraint test")
    assert results.load_result(old)["serial"] == "before-backup"
    assert results.load_result(newer)["serial"] == "after-backup"
    assert workflow.identity(token)["id"] == "tech"


def test_recovery_preserves_pending_password_changes_and_accepts_old_backups(station):
    workflow.set_account("admin", "shift-supervisor", "supervisor", "6842", temporary_password=True)
    path = station / "account-backup.sqlite3"
    backups.snapshot(path)
    workflow.set_account("admin", "shift-supervisor", "supervisor", "9684")
    backups.restore(path, "admin", "new-format")
    token = workflow.login("shift-supervisor", "6842")
    assert workflow.identity(token)["password_change_required"]

    with closing(sqlite3.connect(path)) as old, old:
        old.execute("ALTER TABLE accounts DROP COLUMN password_change_required")
        old.execute("DELETE FROM accounts WHERE role = 'supervisor'")
        old.execute("PRAGMA user_version = 1")
    backups.restore(path, "admin", "old-format")
    token = workflow.login("admin", PASSWORD)
    assert not workflow.identity(token)["password_change_required"]


def test_superadmin_controls_restore_without_replacing_their_credentials(station):
    workflow.set_account("local setup", workflow.SUPERADMIN_ID, "superadmin", "first-owner-password", bootstrap=True)
    recipe = auto_assign_relays(make_recipe())
    workflow.save_design(recipe, "admin", None)
    design_id = recipe.transformer_id
    assert workflow.set_design_enabled(design_id, False, "admin")
    path = station / "owner-backup.sqlite3"
    backups.snapshot(path)
    workflow.set_account("local setup", workflow.SUPERADMIN_ID, "superadmin", "new-owner-password", bootstrap=True)
    assert workflow.set_design_enabled(design_id, True, "admin")
    with pytest.raises(PermissionError, match="Only the station superadmin"):
        backups.restore(path, "admin", "unprivileged restore")
    backups.restore(path, workflow.SUPERADMIN_ID, "superadmin restore")
    assert workflow.login("T7254", "new-owner-password")
    assert workflow.login("T07254", "first-owner-password") is None
    assert workflow.design(design_id)["disabled"] == 1

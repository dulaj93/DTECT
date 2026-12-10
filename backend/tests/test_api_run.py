"""End-to-end through the HTTP API with the hardware simulator."""
import subprocess
import time
from ipaddress import ip_network
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from dtect import config
from dtect.domain.sequence import auto_assign_relays, generate_rules
from dtect.main import app
from dtect.storage import results, workflow
from tests.test_sequence import make_recipe


@pytest.fixture(scope="module")
def client():
    with TestClient(app, base_url="http://localhost", client=("127.0.0.1", 50000)) as c:
        for account, role in (("admin", "admin"), ("engineer", "engineer"), ("quality", "quality"), ("op", "operator")):
            workflow.set_account("test", account, role, "testing-only-123")
        sign_in(c, "admin")
        # wait for the simulated controller to "connect"
        for _ in range(50):
            if c.get("/api/bench").json()["board"]["connected"]:
                break
            time.sleep(0.1)
        yield c


def sign_in(client, account):
    response = client.post("/api/login", json={"id": account, "password": "testing-only-123"})
    assert response.status_code == 200, response.text


def save_test_recipe(client, **changes):
    r = auto_assign_relays(make_recipe())
    r.ratio_rules = generate_rules(r)
    data = r.to_json()
    data.update(changes)
    transformer_id = data["transformer_id"]
    old = workflow.design(transformer_id)
    query = f"?base={old['revision']}" if old else ""
    resp = client.put(f"/api/recipes/{transformer_id}{query}", json=data)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    endpoint = f"/api/recipes/{transformer_id}/{body['revision']}/review"
    assert client.post(endpoint, json={"action": "submit"}).status_code == 200
    sign_in(client, "quality")
    approved = client.post(endpoint, json={"action": "approve"})
    assert approved.status_code == 200, approved.text
    sign_in(client, "admin")
    return body


def prepare(client, serial):
    row = workflow.design("test_230", approved=True)
    response = client.post("/api/run/prepare", json={"transformer_id": "test_230", "serial": serial,
                                                     "order_ref": "API-ORDER", "revision": row["revision"],
                                                     "operator": "spoofed"})
    assert response.status_code == 200, response.text
    assert response.json()["operator"] == "admin"
    return response.json()


def wait_done(client, timeout=30):
    deadline = time.time() + timeout
    while time.time() < deadline:
        s = client.get("/api/run").json()
        if s["state"] == "done":
            return s
        time.sleep(0.2)
    raise AssertionError("run did not finish")


def test_health_and_meta(client):
    assert client.get("/api/health").json()["ok"]
    assert 230 in client.get("/api/meta").json()["supply_levels"]


def test_recipe_round_trip_and_check(client):
    saved = save_test_recipe(client)
    assert saved["issues"] == [] or all(i["level"] == "warning" for i in saved["issues"])
    got = client.get("/api/recipes/test_230").json()
    assert got["primary"][0]["taps"][0]["relay_b"] == 37
    check = client.post("/api/recipes-tools/check", json=got).json()
    assert len(check["steps"]) == 5


def test_supervisor_can_create_and_submit_their_own_design(client):
    workflow.set_account("test", "design-supervisor", "supervisor", "testing-only-123")
    recipe = auto_assign_relays(make_recipe())
    recipe.ratio_rules = generate_rules(recipe)
    payload = recipe.to_json()
    other = {**payload, "transformer_id": "engineering_draft"}
    sign_in(client, "engineer")
    assert client.put("/api/recipes/engineering_draft", json=other).status_code == 200

    sign_in(client, "design-supervisor")
    payload["transformer_id"] = "supervisor_design"
    url = "/api/recipes/supervisor_design"
    assert client.post("/api/recipes-tools/auto-assign", json=payload).status_code == 200
    assert client.post("/api/recipes-tools/generate-steps", json=payload).status_code == 200
    assert client.put(url, json=payload).json()["revision"] == 1
    assert client.get(url).json()["transformer_id"] == "supervisor_design"
    entries = client.get("/api/recipes").json()
    assert any(r["transformer_id"] == "supervisor_design" and r["status"] == "draft" for r in entries)
    assert all(r["transformer_id"] != "engineering_draft" for r in entries)
    assert client.put("/api/recipes/engineering_draft?base=1", json=other).status_code == 403
    assert client.post("/api/recipes/engineering_draft/1/review", json={"action": "submit"}).status_code == 403

    assert client.put(url + "?base=1", json={**payload, "name": "Supervisor revision"}).json()["revision"] == 2
    review = url + "/2/review"
    assert client.post(review, json={"action": "submit"}).json()["status"] == "review"
    assert client.post(review, json={"action": "approve"}).status_code == 403
    sign_in(client, "quality")
    assert client.post(review, json={"action": "return", "comment": "Check the winding labels"}).json()["status"] == "draft"
    sign_in(client, "admin")


def test_full_simulated_run_passes_and_saves(client, monkeypatch):
    save_test_recipe(client)
    bench = client.app.state.bench
    route = Mock(wraps=bench.route)
    monkeypatch.setattr(bench, "route", route)
    s = prepare(client, "SN-001")
    assert s["state"] == "confirm" and len(s["steps"]) == 5
    client.post("/api/run/confirm")
    done = wait_done(client)
    assert done["verdict"] == "PASS", done["message"]
    assert client.app.state.bench.board.result_indicator == "PASS"
    assert all(st["status"] == "pass" for st in done["steps"])
    # Every PASS is confirmed twice while its route stays closed.
    assert all(st["checks"] == "2✓ 0✗" and len(st["attempts"]) == 2 for st in done["steps"])
    assert route.call_count == len(done["steps"])
    assert done["session"] == {"tested": 1, "passed": 1, "failed": 0}
    rid = done["result_id"]
    day, stem = rid.split("/")
    result = client.get(f"/api/results/{day}/{stem}").json()
    assert result["serial"] == "SN-001" and result["verdict"] == "PASS"
    assert result["operator"] == "admin" and result["revision"] == done["recipe"]["revision"]
    assert "S1 full winding" in client.get(f"/api/results/{day}/{stem}/csv").text
    assert client.get("/api/results").json()[0]["serial"] == "SN-001"
    # relays are open and supply is off afterwards
    bench = client.get("/api/bench").json()
    assert bench["route"] is None and bench["supply"]["level"] is None


def test_wrong_winding_voltage_fails(client):
    rec = client.get("/api/recipes/test_230").json()
    # The recipe says S2 is 30 V, the (simulated) transformer actually gives 24 V
    rec["ratio_rules"][3]["measurement_segment"]["nominal_voltage"] = 30
    save_test_recipe(client, ratio_rules=rec["ratio_rules"])
    real = auto_assign_relays(make_recipe())
    client.app.state.bench.world.set_recipe(real)   # what is physically connected
    prepare(client, "SN-002")
    client.app.state.bench.world.set_recipe(real)
    client.post("/api/run/confirm")
    done = wait_done(client)
    assert done["verdict"] == "FAIL"
    assert client.app.state.bench.board.result_indicator == "FAIL"
    assert [s["status"] for s in done["steps"]] == ["pass", "pass", "pass", "fail", "pass"]
    # a FAIL is only concluded after three failing checks
    bad = done["steps"][3]
    assert bad["checks"] == "0✓ 3✗" and len(bad["attempts"]) == 3
    assert "out of tolerance" in bad["error"]


def test_stop_aborts_and_opens_relays(client):
    save_test_recipe(client)
    prepare(client, "SN-003")
    client.post("/api/run/confirm")
    time.sleep(0.3)
    assert client.post("/api/run/estop").json() == {"ok": True}
    s = client.get("/api/run").json()
    assert s["state"] == "done" and s["verdict"] == "ABORTED"
    assert client.get("/api/bench").json()["route"] is None


def test_manual_relay_control_needs_maintenance_role(client):
    sign_in(client, "op")
    route = {"kind": "A", "a1": 1, "a2": 17}
    assert client.post("/api/bench/route", json=route).status_code == 403
    sign_in(client, "admin")
    response = client.post("/api/bench/route", json=route)
    assert response.status_code == 200, response.text
    assert response.json()["route"]["relays"] == [1, 17, 33, 34]
    assert client.post("/api/bench/route", json={**route, "a1": 17}).status_code == 400
    client.post("/api/bench/open")


def test_settings_require_a_maintenance_account(client):
    sign_in(client, "op")
    assert client.get("/api/settings").status_code == 403
    assert client.put("/api/settings", json={}).status_code == 403
    sign_in(client, "admin")
    assert "service_pin" not in client.get("/api/settings").json()


def test_admin_measurement_settings_persist_and_apply_to_operator_run(client, monkeypatch):
    save_test_recipe(client)
    original = client.get("/api/settings").json()
    revised = {**original, "run": {**original["run"], "settle_s": 0.12, "phase_check": False}}
    assert client.put("/api/settings", json=revised).json() == revised
    try:
        with monkeypatch.context() as reload:
            reload.setattr(config, "_settings", None)
            assert config.load_settings().model_dump() == revised
        sign_in(client, "op")
        revision = workflow.design("test_230", approved=True)["revision"]
        start = client.post("/api/run/prepare", json={"transformer_id": "test_230", "revision": revision,
                            "serial": "SETTINGS-OP", "order_ref": "SETTINGS-ORDER"})
        assert start.status_code == 200, start.text
        confirm = client.post("/api/run/confirm")
        assert confirm.status_code == 200, confirm.text
        done = wait_done(client)
        assert done["verdict"] == "PASS", done["message"]
        assert all(step["phase_percent"] is None for step in done["steps"])
        result = client.get(f"/api/results/{done['result_id']}").json()
        assert result["measurement_settings"] == revised["run"]
    finally:
        client.post("/api/run/estop")
        client.post("/api/run/finish")
        sign_in(client, "admin")
        assert client.put("/api/settings", json=original).status_code == 200


def test_results_are_readable_by_every_signed_in_role(client):
    workflow.set_account("test", "results-supervisor", "supervisor", "testing-only-123")
    workflow.set_account("test", "results-maintenance", "maintenance", "testing-only-123")
    result_id = results.save_result({"transformer_id": "test_230", "serial": "RESULTS-LEGACY",
                                     "started_at": "2024-11-07T08:00:00", "steps": []})
    day = result_id.split("/")[0]
    paths = ["/api/results/days", f"/api/results?day={day}", f"/api/results/{day}/summary.csv",
             f"/api/results/{result_id}", f"/api/results/{result_id}/csv"]
    client.post("/api/logout")
    for path in paths:
        assert client.get(path).status_code == 401
    for account in ("op", "results-supervisor", "engineer", "quality", "results-maintenance", "admin"):
        sign_in(client, account)
        days, records, summary, detail, csv = (client.get(path) for path in paths)
        assert day in days.json()
        assert records.json()[0]["result_id"] == result_id
        assert detail.json()["serial"] == "RESULTS-LEGACY"
        assert "RESULTS-LEGACY" in summary.text and "RESULTS-LEGACY" in csv.text


def test_supervisors_manage_operator_temporary_passwords(client):
    sign_in(client, "admin")
    account_url = "/api/accounts/shift-supervisor"
    supervisor = {"role": "supervisor", "password": "2846"}
    assert client.put(account_url, json={**supervisor, "password": "123"}).status_code == 400
    assert client.put(account_url, json=supervisor).status_code == 200

    def login(account, password):
        return client.post("/api/login", json={"id": account, "password": password})

    def change(current, new):
        return client.post("/api/password", json={"current_password": current, "new_password": new})

    assert login("shift-supervisor", "2846").json()["password_change_required"]
    assert client.get("/api/session").json()["password_change_required"]
    assert client.get("/api/accounts").status_code == 403
    assert change("incorrect", "7154").status_code == 400
    assert change("2846", "2846").status_code == 400
    assert change("2846", "12").status_code == 400
    assert change("2846", "7154").json()["password_change_required"] is False
    assert {account["role"] for account in client.get("/api/accounts").json()} == {"operator"}
    assert client.get("/api/audit").status_code == 403

    new_operator = "/api/accounts/new-shift-operator"
    temporary = {"role": "operator", "password": "4927"}
    assert client.put("/api/accounts/admin", json=temporary).status_code == 403
    assert client.put(new_operator, json={**temporary, "role": "supervisor"}).status_code == 403
    assert client.put(new_operator, json=temporary).status_code == 200
    assert client.put(new_operator, json={"role": "operator", "active": False}).status_code == 200
    assert login("new-shift-operator", "4927").status_code == 401
    assert client.put(new_operator, json={"role": "operator", "active": True}).status_code == 200

    assert login("new-shift-operator", "4927").json()["password_change_required"]
    assert client.get("/api/run").status_code == 403
    duplicate = workflow.login("new-shift-operator", "4927")
    assert duplicate
    assert change("4927", "3018").status_code == 200
    assert not workflow.identity(duplicate)
    assert client.get("/api/run").status_code == 200
    assert login("new-shift-operator", "4927").status_code == 401
    assert login("new-shift-operator", "3018").json()["password_change_required"] is False
    previous_session = client.cookies.get(workflow.COOKIE)

    assert login("shift-supervisor", "7154").status_code == 200
    assert client.put(new_operator, json={**temporary, "password": "8192"}).status_code == 200
    assert workflow.identity(previous_session) is None
    assert login("new-shift-operator", "3018").status_code == 401
    assert login("new-shift-operator", "8192").json()["password_change_required"]
    assert change("8192", "67193").status_code == 200
    assert change("67193", "6834").status_code == 200
    assert login("new-shift-operator", "6834").json()["password_change_required"] is False
    sign_in(client, "admin")


def test_sessions_expire_without_activity_and_logout_revokes_cookie(client, monkeypatch):
    now = int(time.time())
    monkeypatch.setattr(workflow, "time", SimpleNamespace(time=lambda: now))
    sign_in(client, "admin")
    before = client.cookies.get(workflow.COOKIE)
    now += 899
    assert client.get("/api/session").json()["id"] == "admin"
    assert client.post("/api/session/activity").status_code == 200
    now += 899
    assert client.get("/api/session").json()["id"] == "admin"
    now += 1
    assert client.get("/api/session").json() is None
    assert client.post("/api/session/activity").status_code == 401
    runner = client.app.state.runner
    with monkeypatch.context() as armed:
        armed.setattr(runner, "operator", "admin")
        armed.setattr(runner, "scan_permit", "pending-scan")
        assert client.post("/api/logout").status_code == 200
        assert runner.scan_permit is None
    sign_in(client, "admin")
    current = client.cookies.get(workflow.COOKIE)
    assert current != before
    assert client.post("/api/logout").status_code == 200
    assert workflow.identity(current) is None
    sign_in(client, "admin")


def test_superadmin_aliases_and_deletion_permissions(client):
    sign_in(client, "admin")
    design = save_test_recipe(client, transformer_id="deletion-test")
    path = "/api/recipes/deletion-test"
    account = "/api/accounts/delete-me"
    assert client.put(account, json={"role": "operator", "password": "1234"}).status_code == 200
    result_id = results.save_result({"transformer_id": "deletion-test", "serial": "DELETE-001", "steps": [],
                                     "started_at": "2020-01-01T08:00:00", "verdict": "PASS"})
    result = f"/api/results/{result_id}"
    assert client.put("/api/accounts/T7254", json={"role": "operator", "password": "1234"}).status_code == 403
    assert client.put(account, json={"role": "operator", "active": False}).status_code == 200
    assert client.put(path + "/availability", json={"enabled": False}).status_code == 200
    assert client.delete(path).status_code == 403
    assert client.delete(account).status_code == 403
    assert client.delete(result).status_code == 403
    workflow.set_account("test", "disable-supervisor", "supervisor", "testing-only-123")
    sign_in(client, "disable-supervisor")
    assert client.put(path + "/availability", json={"enabled": True}).status_code == 200
    assert client.put(path + "/availability", json={"enabled": False}).status_code == 200
    assert client.delete(path).status_code == 403
    sign_in(client, "op")
    assert client.get(path).status_code == 404
    assert client.post("/api/run/order", json={"transformer_id": "deletion-test", "revision": design["revision"],
                                                "order_ref": "DISABLED-ORDER"}).status_code == 400
    workflow.set_account("local setup", workflow.SUPERADMIN_ID, "superadmin", "testing-only-123", bootstrap=True)
    for alias in ("T07254", "t07254", "T7254"):
        assert client.post("/api/login", json={"id": alias, "password": "wrong"}).status_code == 401
        sign_in(client, alias)
        assert client.get("/api/session").json()["role"] == "superadmin"
    assert client.get("/api/settings").status_code == 200
    assert client.delete("/api/accounts/T7254").status_code == 403
    assert client.delete(path).status_code == 200
    assert client.get(result).status_code == 200
    assert client.delete(account).status_code == 200
    assert client.delete(result).status_code == 200
    assert client.get(result).status_code == 404
    audit = client.get("/api/audit").json()
    assert any(row["action"] == "account deleted" for row in audit)
    assert client.delete(f"/api/audit/{audit[0]['number']}").status_code == 200
    sign_in(client, "admin")


def test_exit_to_terminal_needs_maintenance_and_the_pi_command(client, monkeypatch):
    from dtect.api import settings as settings_api
    sign_in(client, "op")
    assert client.post("/api/service/terminal").status_code == 403
    sign_in(client, "admin")
    monkeypatch.setattr(settings_api, "DTECT_COMMAND", "/nonexistent/dtect")
    assert client.get("/api/meta").json()["kiosk_exit"] is False
    r = client.post("/api/service/terminal")
    assert r.status_code == 400 and "Raspberry Pi" in r.json()["detail"]


def test_exit_to_raspberry_pi_schedules_shutdown_only_for_the_installed_service(client, monkeypatch):
    from dtect.api import settings as settings_api

    sign_in(client, "admin")
    runner = client.app.state.runner
    launch_terminal = Mock()
    monkeypatch.setattr(runner, "_closing", False)
    monkeypatch.setattr(settings_api, "kiosk_exit_available", lambda: True)
    monkeypatch.setattr(settings_api, "_running_as_pi_service", lambda: False)
    monkeypatch.setattr(settings_api.subprocess, "run", launch_terminal)
    assert client.get("/api/meta").json()["terminal_exit"] is False
    assert client.post("/api/service/terminal").status_code == 400
    launch_terminal.assert_not_called()

    monkeypatch.setattr(settings_api, "_running_as_pi_service", lambda: True)
    assert client.get("/api/meta").json()["terminal_exit"] is True
    with monkeypatch.context() as unavailable:
        unavailable.setattr(runner.bench, "safe_off", lambda: False)
        assert client.post("/api/service/terminal").status_code == 409
        assert runner._closing is False
        launch_terminal.assert_not_called()

    assert client.post("/api/service/terminal").json() == {"ok": True}
    assert launch_terminal.call_args.args[0] == ["sudo", "-n", settings_api.DTECT_COMMAND, "terminal"]
    assert runner._closing is True


@pytest.mark.parametrize("account", [None, *workflow.ROLES])
def test_pi_poweroff_available_to_local_bench_when_idle(client, monkeypatch, account):
    from dtect.api import settings as settings_api

    runner = client.app.state.runner
    command = Mock()
    monkeypatch.setattr(settings_api, "kiosk_exit_available", lambda: True)
    monkeypatch.setattr(settings_api.subprocess, "run", command)
    monkeypatch.setattr(runner, "_closing", False)
    remote = TestClient(app, base_url="https://dtect.test", client=("192.0.2.10", 50000))
    url = "/api/station/poweroff"

    assert remote.post(url).status_code == 403
    assert client.post(url, headers={"Host": "external.test"}).status_code == 403
    assert client.post(url, headers={"Origin": "http://external.test"}).status_code == 403
    client.post("/api/logout")
    if account == "superadmin":
        workflow.set_account("local setup", workflow.SUPERADMIN_ID, account, "testing-only-123", bootstrap=True)
        sign_in(client, workflow.SUPERADMIN_ID)
    elif account:
        workflow.set_account("test", "poweroff-test", account, "testing-only-123",
                             temporary_password=account == "supervisor")
        sign_in(client, "poweroff-test")
    with monkeypatch.context() as busy:
        busy.setattr(runner, "scan_permit", "pending-scan")
        assert client.post(url).status_code == 400
    command.assert_not_called()

    assert client.post(url).json() == {"ok": True}
    assert command.call_args.args[0] == ["sudo", "-n", settings_api.DTECT_COMMAND, "poweroff"]
    assert runner._closing
    assert client.post(url).status_code == 400
    command.assert_called_once()
    sign_in(client, "admin")


def test_pi_poweroff_command_failure_releases_station(client, monkeypatch, caplog):
    from dtect.api import settings as settings_api

    runner = client.app.state.runner
    command = Mock(side_effect=subprocess.CalledProcessError(
        1, "dtect poweroff", output="dtect status  what is running", stderr="",
    ))
    monkeypatch.setattr(settings_api, "kiosk_exit_available", lambda: True)
    monkeypatch.setattr(settings_api.subprocess, "run", command)
    monkeypatch.setattr(runner, "_closing", False)

    sign_in(client, "admin")
    response = client.post("/api/station/poweroff")
    assert response.status_code == 500
    assert "Could not schedule" in response.json()["detail"]
    assert "Shutdown command output: dtect status" in caplog.text
    assert not runner._closing


def _scripted_run(client, monkeypatch, outcomes):
    """Run test_230 with each check's pass/fail taken from `outcomes` (step by step)."""
    save_test_recipe(client)
    runner = client.app.state.runner
    real = type(runner)._measure
    seq = iter(outcomes)

    def fake(self, step, v1, v2, exc):
        a = real(self, step, v1, v2, exc)
        ok = next(seq, True)
        a.update(passed=ok, error=None if ok else "scripted fail")
        return a

    monkeypatch.setattr(type(runner), "_measure", fake)
    prepare(client, "SN-SCRIPT")
    client.post("/api/run/confirm")
    return wait_done(client)


def test_one_bad_check_does_not_fail_a_step(client, monkeypatch):
    # step 1: fail, pass, pass -> PASS (flagged as inconsistent); other steps pass twice
    done = _scripted_run(client, monkeypatch, [False, True, True])
    s = done["steps"][0]
    assert s["status"] == "pass" and s["checks"] == "2✓ 1✗"
    assert "inconsistent" in s["error"]
    assert done["verdict"] == "PASS"


def test_fail_needs_three_failing_checks(client, monkeypatch):
    # step 1: pass, fail, fail, fail -> FAIL after 4 checks
    done = _scripted_run(client, monkeypatch, [True, False, False, False])
    s = done["steps"][0]
    assert s["status"] == "fail" and s["checks"] == "1✓ 3✗" and len(s["attempts"]) == 4
    assert done["verdict"] == "FAIL"


def test_operator_sees_only_released_revisions_and_starts_scanned_unit(client):
    approved = save_test_recipe(client)
    revision = approved["revision"]
    draft = client.put(f"/api/recipes/test_230?base={revision}", json=approved["recipe"]).json()
    review = f"/api/recipes/test_230/{draft['revision']}/review"
    assert client.post(review, json={"action": "submit"}).status_code == 200
    assert client.post(review, json={"action": "approve"}).status_code == 400
    sign_in(client, "op")
    available = client.get("/api/recipes").json()
    assert [(r["transformer_id"], r["revision"]) for r in available] == [("test_230", revision)]
    assert client.get(f"/api/recipes/test_230?revision={draft['revision']}").status_code == 404
    assert client.get("/api/results").status_code == 200
    body = {"transformer_id": "test_230", "serial": "BAR-001", "scan_id": str(uuid4()), "order_ref": "RELEASED-ORDER"}
    assert client.post("/api/run/prepare", json={**body, "revision": draft["revision"]}).status_code == 400
    started = client.post("/api/run/prepare", json={**body, "revision": revision}).json()
    assert started["state"] == "running" and started["operator"] == "op"
    repeated = client.post("/api/run/prepare", json={**body, "revision": revision}).json()
    assert repeated["started_at"] == started["started_at"]
    done = wait_done(client)
    assert done["result_id"] and done["verdict"] == "PASS"
    assert client.post("/api/run/next", json={"serial": "BAR-001"}).status_code == 400
    client.post("/api/run/finish")
    sign_in(client, "quality")
    assert client.post(review, json={"action": "approve"}).status_code == 200
    result = client.get(f"/api/results/{done['result_id']}").json()
    assert result["revision"] == revision and result["operator"] == "op"
    sign_in(client, "admin")


def test_order_history_and_scan_next_without_reconfirming(client, monkeypatch):
    approved = save_test_recipe(client)
    revision = approved["revision"]
    order = "PO-120/7 & A"
    previous = {"transformer_id": "test_230", "serial": "BAR-PREV", "operator": "previous-op",
                "started_at": "2024-12-31T08:00:00", "steps": [], "order_ref": order, "verdict": "PASS"}
    prior_result = results.save_result(previous)
    other_result = results.save_result({**previous, "order_ref": "PO-120/70"})
    legacy_result = results.save_result({**previous, "order_ref": None})

    sign_in(client, "op")
    assert client.get("/api/results", params={"order_ref": order}).json()[0]["result_id"] == prior_result
    assert client.get(f"/api/results/{legacy_result}").status_code == 200
    assert client.get("/api/results", params={"order_ref": "PO-120/70"}).json()[0]["result_id"] == other_result
    body = {"transformer_id": "test_230", "revision": revision, "order_ref": f" {order} "}
    assert client.post("/api/run/prepare", json={"transformer_id": "test_230", "revision": revision,
                                                "serial": "NO-ORDER"}).status_code == 422
    assert client.post("/api/run/order", json={**body, "order_ref": "   "}).status_code == 400
    opened = client.post("/api/run/order", json=body).json()
    assert opened["order_ref"] == order and opened["state"] == "idle" and not opened["serial"]
    assert client.get("/api/run/design").json()["transformer_id"] == "test_230"

    # Exercise the physical-bench confirmation path with the simulator still connected.
    runner = client.app.state.runner
    monkeypatch.setattr(runner.bench.settings.supply, "mode", "auto")
    monkeypatch.setattr(type(runner.bench), "simulated", property(lambda _: False))
    session = {"order_id": opened["order_id"]}
    scan = {**session, "scan_id": str(uuid4()), "serial": "BAR-ORDER-001"}
    assert client.post("/api/run/scan", json=scan).status_code == 400
    permit = client.post("/api/run/arm", json=session).json()["scan_permit"]
    assert client.get("/api/run").json()["state"] == "idle"
    assert client.post("/api/run/estop").status_code == 200
    assert client.post("/api/run/scan", json={**scan, "permit": permit}).status_code == 400
    new_permit = client.post("/api/run/arm", json=session).json()["scan_permit"]
    assert new_permit != permit
    assert client.post("/api/run/scan", json={**scan, "permit": permit}).status_code == 400
    scan["permit"] = new_permit
    started = client.post("/api/run/scan", json=scan).json()
    assert started["state"] == "running" and not started["scan_permit"]
    assert client.post("/api/run/scan", json=scan).json()["started_at"] == started["started_at"]
    done = wait_done(client)
    assert done["verdict"] == "PASS", done["message"]
    history = client.get("/api/results", params={"order_ref": order}).json()
    assert {row["result_id"] for row in history} == {prior_result, done["result_id"]}
    detail = client.get(f"/api/results/{done['result_id']}").json()
    assert detail["order_ref"] == order and detail["revision"] == revision and detail["operator"] == "op"
    assert "order_ref," + order in client.get(f"/api/results/{done['result_id']}/csv").text
    assert client.post("/api/run/scan", json={**scan, "scan_id": str(uuid4())}).status_code == 400
    next_permit = done["scan_permit"]
    assert next_permit and next_permit != new_permit
    next_scan = {**session, "serial": "BAR-ORDER-002", "scan_id": str(uuid4()), "permit": next_permit}
    assert client.post("/api/run/scan", json={**next_scan, "serial": scan["serial"]}).status_code == 400
    assert client.get("/api/run").json()["scan_permit"] == next_permit
    assert client.post("/api/run/scan", json=next_scan).json()["state"] == "running"
    done = wait_done(client)
    assert done["verdict"] == "PASS" and done["serial"] == next_scan["serial"]
    assert done["session"] == {"tested": 2, "passed": 2, "failed": 0}
    assert runner.bench.board.result_indicator == "PASS"
    assert client.post("/api/run/cancel").json()["scan_permit"] is None
    assert client.post("/api/run/scan", json={**next_scan, "scan_id": str(uuid4()),
                                            "permit": done["scan_permit"]}).status_code == 400
    assert client.post("/api/run/finish").status_code == 200
    assert runner.bench.board.result_indicator is None
    reopened = client.post("/api/run/order", json=body).json()
    assert reopened["order_id"] != opened["order_id"] and reopened["scan_permit"] is None
    assert client.post("/api/run/finish").status_code == 200
    sign_in(client, "admin")


def test_remote_client_cannot_directly_start_the_bench(client):
    remote = TestClient(app, base_url="https://dtect.test", client=("192.0.2.10", 50000))
    sign_in(remote, "op")
    assert remote.get("/api/session").json()["station"] is False
    assert remote.post("/api/run/confirm").status_code == 403


def test_http_lan_access_is_opt_in_and_keeps_bench_controls_local(client, monkeypatch):
    lan = TestClient(app, base_url="http://10.250.232.70:8000", client=("10.250.232.80", 50000))
    outside = TestClient(app, base_url="http://10.250.232.70:8000", client=("10.250.233.80", 50000))
    monkeypatch.setattr(config, "HTTP_LAN_SUBNET", None)
    assert lan.get("/api/health").status_code == 403

    monkeypatch.setattr(config, "HTTP_LAN_SUBNET", ip_network("10.250.232.0/24"))
    sign_in(lan, "op")
    assert lan.get("/api/session").json()["station"] is False
    assert lan.get("/api/results").status_code == 200
    assert lan.post("/api/run/confirm").status_code == 403
    assert lan.post("/api/run/estop").status_code == 403
    assert outside.get("/api/health").status_code == 403


def test_stop_prevents_output_if_worker_has_not_switched_supply(client, monkeypatch):
    from threading import Event, Thread

    save_test_recipe(client)
    prepare(client, "SN-STOP-RACE")
    runner = client.app.state.runner
    waiting, release, shutdown = Event(), Event(), Event()
    real_message = runner._set_message
    real_safe_off = runner.bench.safe_off
    real_supply = runner.bench.set_supply
    enabled = []

    def message(text):
        if not waiting.is_set():
            waiting.set()
            assert release.wait(5)
        real_message(text)

    def off():
        result = real_safe_off()
        shutdown.set()
        return result

    def supply(level):
        if level is not None:
            enabled.append(level)
        real_supply(level)

    monkeypatch.setattr(runner, "_set_message", message)
    monkeypatch.setattr(runner.bench, "safe_off", off)
    monkeypatch.setattr(runner.bench, "set_supply", supply)
    runner.bench.board.set_result_indicator("PASS")
    assert client.post("/api/run/confirm").status_code == 200
    assert runner.bench.board.result_indicator is None
    stopper = Thread(target=runner.stop)
    try:
        assert waiting.wait(5)
        stopper.start()
        assert shutdown.wait(5)
    finally:
        release.set()
        if stopper.ident is not None:
            stopper.join(5)
    done = wait_done(client)
    assert done["verdict"] == "ABORTED"
    assert runner.bench.board.result_indicator is None
    assert done["result_id"]
    assert enabled == []

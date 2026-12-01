"""End-to-end through the HTTP API with the hardware simulator."""
import time

import pytest
from fastapi.testclient import TestClient

from dtect.domain.sequence import auto_assign_relays, generate_rules
from dtect.main import app
from tests.test_sequence import make_recipe


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        # wait for the simulated controller to "connect"
        for _ in range(50):
            if c.get("/api/bench").json()["board"]["connected"]:
                break
            time.sleep(0.1)
        yield c


def save_test_recipe(client, **changes):
    r = auto_assign_relays(make_recipe())
    r.ratio_rules = generate_rules(r)
    data = r.to_json()
    data.update(changes)
    resp = client.put(f"/api/recipes/{r.transformer_id}", json=data)
    assert resp.status_code == 200, resp.text
    return resp.json()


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


def test_full_simulated_run_passes_and_saves(client):
    save_test_recipe(client)
    s = client.post("/api/run/prepare", json={"transformer_id": "test_230", "operator": "Dulaj",
                                             "serial": "SN-001"}).json()
    assert s["state"] == "confirm" and len(s["steps"]) == 5
    client.post("/api/run/confirm")
    done = wait_done(client)
    assert done["verdict"] == "PASS", done["message"]
    assert all(st["status"] == "pass" for st in done["steps"])
    # every PASS is confirmed by two independent checks
    assert all(st["checks"] == "2✓ 0✗" and len(st["attempts"]) == 2 for st in done["steps"])
    assert done["session"] == {"tested": 1, "passed": 1, "failed": 0}
    rid = done["result_id"]
    day, stem = rid.split("/")
    result = client.get(f"/api/results/{day}/{stem}").json()
    assert result["serial"] == "SN-001" and result["verdict"] == "PASS"
    assert "S1 full winding" in client.get(f"/api/results/{day}/{stem}/csv").text
    assert client.get("/api/results").json()[0]["serial"] == "SN-001"
    # relays are open and supply is off afterwards
    bench = client.get("/api/bench").json()
    assert bench["route"] is None and bench["supply"]["level"] is None


def test_wrong_winding_voltage_fails(client):
    rec = client.get("/api/recipes/test_230").json()
    # The recipe says S2 is 30 V, the (simulated) transformer actually gives 24 V
    rec["ratio_rules"][3]["measurement_segment"]["nominal_voltage"] = 30
    client.put("/api/recipes/test_230", json=rec)
    real = auto_assign_relays(make_recipe())
    client.app.state.bench.world.set_recipe(real)   # what is physically connected
    client.post("/api/run/prepare", json={"transformer_id": "test_230", "operator": "Dulaj",
                                         "serial": "SN-002"})
    client.app.state.bench.world.set_recipe(real)
    client.post("/api/run/confirm")
    done = wait_done(client)
    assert done["verdict"] == "FAIL"
    assert [s["status"] for s in done["steps"]] == ["pass", "pass", "pass", "fail", "pass"]
    # a FAIL is only concluded after three failing checks
    bad = done["steps"][3]
    assert bad["checks"] == "0✓ 3✗" and len(bad["attempts"]) == 3
    assert "out of tolerance" in bad["error"]


def test_stop_aborts_and_opens_relays(client):
    save_test_recipe(client)
    client.post("/api/run/prepare", json={"transformer_id": "test_230", "serial": "SN-003"})
    client.post("/api/run/confirm")
    time.sleep(0.3)
    s = client.post("/api/run/estop").json()
    assert s["state"] == "done" and s["verdict"] == "ABORTED"
    assert client.get("/api/bench").json()["route"] is None


def test_manual_relay_control_needs_pin(client):
    r = client.post("/api/bench/route", json={"kind": "A", "a1": 1, "a2": 17})
    assert r.status_code == 403
    r = client.post("/api/bench/route", json={"kind": "A", "a1": 1, "a2": 17},
                    headers={"X-Service-Pin": "1234"})
    assert r.status_code == 200 and r.json()["route"]["relays"] == [1, 17, 33, 34]
    bad = client.post("/api/bench/route", json={"kind": "A", "a1": 17, "a2": 18},
                      headers={"X-Service-Pin": "1234"})
    assert bad.status_code == 400
    client.post("/api/bench/open")


def test_settings_hide_pin_and_require_it(client):
    s = client.get("/api/settings").json()
    assert s["service_pin"] == ""
    assert client.put("/api/settings", json=s).status_code == 403
    assert client.post("/api/service/unlock", json={"pin": "1234"}).status_code == 200


def test_exit_to_terminal_needs_pin_and_the_pi_command(client, monkeypatch):
    from dtect.api import settings as settings_api
    assert client.post("/api/service/terminal").status_code == 403
    monkeypatch.setattr(settings_api, "DTECT_COMMAND", "/nonexistent/dtect")
    assert client.get("/api/meta").json()["kiosk_exit"] is False
    r = client.post("/api/service/terminal", headers={"X-Service-Pin": "1234"})
    assert r.status_code == 400 and "Raspberry Pi" in r.json()["detail"]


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
    client.post("/api/run/prepare", json={"transformer_id": "test_230", "serial": "SN-SCRIPT"})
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

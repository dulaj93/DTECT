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

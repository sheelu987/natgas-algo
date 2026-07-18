"""Iter9 integration tests: max_reentries + reentry_count round-trip + reset-reentry endpoint."""
import os
import requests
import pytest

BASE = (os.environ.get("REACT_APP_BACKEND_URL") or "http://localhost:8001").rstrip("/")
ADMIN_EMAIL = os.environ.get("TEST_ADMIN_EMAIL", "susheel@rachialgo.com")
ADMIN_PASS = os.environ.get("TEST_ADMIN_PASSWORD", "")


@pytest.fixture(scope="module")
def token():
    r = requests.post(f"{BASE}/api/auth/login", json={"email": ADMIN_EMAIL, "password": ADMIN_PASS}, timeout=15)
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


@pytest.fixture(scope="module")
def h(token):
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}


def test_health_scheduler_and_scrip(h):
    r = requests.get(f"{BASE}/api/health", timeout=10)
    assert r.status_code == 200
    j = r.json()
    assert j.get("scrip_loaded") is True
    assert j.get("scheduler_running") is True


def test_login_ok(token):
    assert isinstance(token, str) and len(token) > 20


def test_strategy_roundtrip_max_reentries(h):
    payload = {
        "name": "TEST_iter9_natgas",
        "symbol": "NATURALGAS",
        "option_type": "CE",
        "moneyness": "ATM",
        "action": "BUY",
        "quantity": 1,
        "sl_points": 2.0,
        "target_gap": 5.0,
        "t1_qty_pct": 100,
        "t2_qty_pct": 0,
        "t3_qty_pct": 0,
        "max_reentries": 3,
        "reentry_count": 0,
        "enabled": False,
    }
    r = requests.post(f"{BASE}/api/strategy", json=payload, headers=h, timeout=15)
    assert r.status_code == 200, r.text
    sid = r.json()["id"]
    try:
        # GET list and find our strategy
        r2 = requests.get(f"{BASE}/api/strategy", headers=h, timeout=15)
        assert r2.status_code == 200
        items = r2.json()
        me = next((x for x in items if x["id"] == sid), None)
        assert me is not None, "strategy not returned in list"
        assert me.get("max_reentries") == 3
        assert me.get("reentry_count") == 0
        assert me.get("t1_qty_pct") == 100
        assert me.get("t2_qty_pct") == 0
        assert me.get("t3_qty_pct") == 0

        # Simulate reentry_count=2 by re-posting via PUT-equivalent (POST /strategy upserts by id? check)
        payload_update = {**payload, "id": sid, "reentry_count": 2}
        r3 = requests.post(f"{BASE}/api/strategy", json=payload_update, headers=h, timeout=15)
        assert r3.status_code == 200, r3.text

        r4 = requests.get(f"{BASE}/api/strategy", headers=h, timeout=15)
        me2 = next((x for x in r4.json() if x["id"] == sid), None)
        assert me2.get("reentry_count") == 2, f"reentry_count not persisted: {me2}"

        # Reset endpoint
        r5 = requests.post(f"{BASE}/api/strategy/{sid}/reset-reentry", headers=h, timeout=15)
        assert r5.status_code == 200, r5.text
        assert r5.json().get("reentry_count") == 0

        r6 = requests.get(f"{BASE}/api/strategy", headers=h, timeout=15)
        me3 = next((x for x in r6.json() if x["id"] == sid), None)
        assert me3.get("reentry_count") == 0
    finally:
        requests.delete(f"{BASE}/api/strategy/{sid}", headers=h, timeout=15)


def test_reset_reentry_404(h):
    r = requests.post(f"{BASE}/api/strategy/nonexistent-sid-xyz/reset-reentry", headers=h, timeout=15)
    assert r.status_code == 404, r.text


def test_broker_live_persist(h):
    # regression from iter6
    payload = {"mode": "LIVE", "client_id": "1110864931", "kill_switch": False}
    r = requests.post(f"{BASE}/api/broker/config", json=payload, headers=h, timeout=15)
    assert r.status_code == 200, r.text
    r2 = requests.get(f"{BASE}/api/broker/config", headers=h, timeout=15)
    assert r2.status_code == 200
    assert r2.json().get("mode") == "LIVE"


def test_runtime_ip_matches_bool(h):
    r = requests.get(f"{BASE}/api/broker/runtime-ip", headers=h, timeout=15)
    assert r.status_code == 200
    j = r.json()
    assert "matches" in j
    assert isinstance(j["matches"], bool)


def test_scrip_resolve_natgas(h):
    r = requests.get(f"{BASE}/api/scrip/resolve?symbol=NATURALGAS&option_type=CE&moneyness=ATM", headers=h, timeout=20)
    assert r.status_code == 200, r.text
    j = r.json()
    assert "available_strikes" in j
    assert isinstance(j["available_strikes"], list)

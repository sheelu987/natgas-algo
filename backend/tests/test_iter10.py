"""Iter10: reentry_grace_seconds round-trip + regressions."""
import os
import requests
import pytest

BASE = os.environ.get("REACT_APP_BACKEND_URL", "http://localhost:8001").rstrip("/")
if "REACT_APP_BACKEND_URL" not in os.environ:
    try:
        with open("/app/frontend/.env") as f:
            for line in f:
                if line.startswith("REACT_APP_BACKEND_URL="):
                    BASE = line.split("=", 1)[1].strip().rstrip("/")
    except FileNotFoundError:
        pass

EMAIL = os.environ.get("TEST_ADMIN_EMAIL", "susheel@rachialgo.com")
PWD = os.environ.get("TEST_ADMIN_PASSWORD", "")


@pytest.fixture(scope="module")
def token():
    r = requests.post(f"{BASE}/api/auth/login", json={"email": EMAIL, "password": PWD}, timeout=15)
    assert r.status_code == 200, r.text
    j = r.json()
    return j.get("access_token") or j.get("token")


@pytest.fixture(scope="module")
def h(token):
    return {"Authorization": f"Bearer {token}"}


def test_health():
    r = requests.get(f"{BASE}/api/health", timeout=10)
    assert r.status_code == 200
    d = r.json()
    assert d.get("scrip_loaded") is True
    assert d.get("scheduler_running") is True


def test_strategy_list_has_grace_field(h):
    r = requests.get(f"{BASE}/api/strategy", headers=h, timeout=10)
    assert r.status_code == 200
    items = r.json()
    assert isinstance(items, list)
    if items:
        assert "reentry_grace_seconds" in items[0], f"missing field in: {list(items[0].keys())}"


def test_grace_roundtrip_30(h):
    payload = {
        "name": "TEST_grace30",
        "underlying": "NIFTY",
        "reentry_grace_seconds": 30,
    }
    r = requests.post(f"{BASE}/api/strategy", headers=h, json=payload, timeout=10)
    assert r.status_code in (200, 201), r.text
    sid = r.json().get("id") or r.json().get("_id")
    # verify via GET list
    r2 = requests.get(f"{BASE}/api/strategy", headers=h, timeout=10)
    matched = [x for x in r2.json() if x.get("name") == "TEST_grace30"]
    assert matched, "strategy not persisted"
    assert matched[0]["reentry_grace_seconds"] == 30
    # cleanup
    if sid:
        requests.delete(f"{BASE}/api/strategy/{sid}", headers=h, timeout=10)


def test_grace_roundtrip_zero_default(h):
    payload = {"name": "TEST_grace0", "underlying": "NIFTY"}
    r = requests.post(f"{BASE}/api/strategy", headers=h, json=payload, timeout=10)
    assert r.status_code in (200, 201), r.text
    sid = r.json().get("id") or r.json().get("_id")
    r2 = requests.get(f"{BASE}/api/strategy", headers=h, timeout=10)
    matched = [x for x in r2.json() if x.get("name") == "TEST_grace0"]
    assert matched
    assert matched[0]["reentry_grace_seconds"] == 0
    if sid:
        requests.delete(f"{BASE}/api/strategy/{sid}", headers=h, timeout=10)

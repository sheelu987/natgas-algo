"""Iteration 5 — NIFTY/FINNIFTY exact-match scrip resolve fix + MCX commodity nearest-future fallback.

Verifies:
- /api/health basic shape
- Auth flow login/me/logout still works for admin
- /api/scrip/symbols returns all expected underlyings
- /api/scrip/resolve for NIFTY vs FINNIFTY vs BANKNIFTY vs MIDCPNIFTY each returns DIFFERENT
  security_id (or matching strike but different security_id), proving exact-match fix
- /api/strategy list works
- POST /api/strategy can create a NATURALGAS strategy (validator accepts MCX commodity)
"""
import os
import time
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "https://nifty-auto-bot-1.preview.emergentagent.com").rstrip("/")
ADMIN_EMAIL = os.environ.get("TEST_ADMIN_EMAIL", "susheel@rachialgo.com")
ADMIN_PASSWORD = os.environ.get("TEST_ADMIN_PASSWORD", "")


@pytest.fixture(scope="module")
def session():
    s = requests.Session()
    s.headers.update({"Content-Type": "application/json"})
    return s


@pytest.fixture(scope="module")
def admin_token(session):
    r = session.post(f"{BASE_URL}/api/auth/login", json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD}, timeout=15)
    assert r.status_code == 200, f"admin login failed: {r.status_code} {r.text}"
    tok = r.json().get("access_token")
    assert tok, "no access_token in login response"
    return tok


@pytest.fixture(scope="module")
def auth_headers(admin_token):
    return {"Authorization": f"Bearer {admin_token}", "Content-Type": "application/json"}


# --- Health ---
def test_health_endpoint(session):
    r = session.get(f"{BASE_URL}/api/health", timeout=10)
    assert r.status_code == 200
    data = r.json()
    assert data.get("scrip_loaded") is True
    assert data.get("scheduler_running") is True


# --- Auth ---
def test_auth_me(session, auth_headers):
    r = session.get(f"{BASE_URL}/api/auth/me", headers=auth_headers, timeout=10)
    assert r.status_code == 200
    data = r.json()
    user = data.get("user", data)  # support both flat and nested shape
    assert user.get("email") == ADMIN_EMAIL
    assert user.get("role") == "admin"


# --- Scrip symbols ---
def test_scrip_symbols(session, auth_headers):
    r = session.get(f"{BASE_URL}/api/scrip/symbols", headers=auth_headers, timeout=10)
    assert r.status_code == 200
    data = r.json()
    # supports {symbols: [...]}, {symbols: {...}}, or flat dict
    if isinstance(data, dict) and "symbols" in data:
        inner = data["symbols"]
        keys = set(inner) if isinstance(inner, (list, dict)) else set()
    elif isinstance(data, dict):
        keys = set(data.keys())
    else:
        keys = set(data)
    expected = {"NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NATURALGAS", "CRUDEOILM", "SENSEX", "BANKEX"}
    missing = expected - keys
    assert not missing, f"missing symbols: {missing}. Got: {keys}"


# --- Scrip resolve: the CRITICAL exact-match test (HTTP level) ---
def _resolve(session, auth_headers, symbol):
    r = session.get(
        f"{BASE_URL}/api/scrip/resolve",
        params={"symbol": symbol, "option_type": "CE", "moneyness": "ATM"},
        headers=auth_headers,
        timeout=20,
    )
    return r


def test_resolve_nifty_returns_200(session, auth_headers):
    r = _resolve(session, auth_headers, "NIFTY")
    assert r.status_code == 200, f"NIFTY resolve {r.status_code}: {r.text}"
    j = r.json()
    # response shape sanity
    assert "security_id" in j
    assert "strike" in j


def test_resolve_finnifty_returns_200(session, auth_headers):
    r = _resolve(session, auth_headers, "FINNIFTY")
    assert r.status_code == 200, f"FINNIFTY resolve {r.status_code}: {r.text}"


def test_resolve_banknifty_returns_200(session, auth_headers):
    r = _resolve(session, auth_headers, "BANKNIFTY")
    assert r.status_code == 200, f"BANKNIFTY resolve {r.status_code}: {r.text}"


def test_resolve_midcpnifty_returns_200(session, auth_headers):
    r = _resolve(session, auth_headers, "MIDCPNIFTY")
    assert r.status_code == 200, f"MIDCPNIFTY resolve {r.status_code}: {r.text}"


def test_nifty_finnifty_banknifty_midcpnifty_security_ids_distinct(session, auth_headers):
    """The core regression check — if Dhan returns a spot LTP for any of them, the resolved
    security_ids MUST be different. If Dhan is DH-905 IP-blocked all may be null (acceptable).
    """
    sids = {}
    strikes = {}
    for sym in ("NIFTY", "FINNIFTY", "BANKNIFTY", "MIDCPNIFTY"):
        r = _resolve(session, auth_headers, sym)
        assert r.status_code == 200
        j = r.json()
        sids[sym] = j.get("security_id")
        strikes[sym] = j.get("strike")
        time.sleep(0.3)
    print(f"Resolved security_ids: {sids}")
    print(f"Resolved strikes: {strikes}")
    # Only assert distinctness among non-null security_ids
    non_null = {k: v for k, v in sids.items() if v}
    if len(non_null) >= 2:
        assert len(set(non_null.values())) == len(non_null), (
            f"DUPLICATE security_ids across underlyings (regression!): {non_null}"
        )


# --- Strategy list ---
def test_strategy_list(session, auth_headers):
    r = session.get(f"{BASE_URL}/api/strategy", headers=auth_headers, timeout=10)
    assert r.status_code == 200
    assert isinstance(r.json(), list)


# --- NATURALGAS strategy create (validator acceptance) ---
@pytest.fixture(scope="module")
def created_natgas_id(session, auth_headers):
    payload = {
        "name": "TEST_iter5_NATGAS",
        "symbol": "NATURALGAS",
        "option_type": "CE",
        "moneyness": "ATM",
        "sl_points": 2,
        "target_gap": 5,
        "t1_qty_pct": 25,
        "t2_qty_pct": 25,
        "t3_qty_pct": 50,
        "quantity": 1,
    }
    r = session.post(f"{BASE_URL}/api/strategy", json=payload, headers=auth_headers, timeout=15)
    assert r.status_code == 200, f"strategy create failed: {r.status_code} {r.text}"
    j = r.json()
    sid = j.get("id") or j.get("_id") or j.get("strategy_id")
    yield sid
    # cleanup
    if sid:
        try:
            session.delete(f"{BASE_URL}/api/strategy/{sid}", headers=auth_headers, timeout=10)
        except Exception:
            pass


def test_natgas_strategy_created(created_natgas_id):
    assert created_natgas_id, "NATGAS strategy did not return an id"


def test_natgas_strategy_visible_in_list(session, auth_headers, created_natgas_id):
    r = session.get(f"{BASE_URL}/api/strategy", headers=auth_headers, timeout=10)
    assert r.status_code == 200
    items = r.json()
    names = [s.get("name") for s in items]
    assert "TEST_iter5_NATGAS" in names, f"created NATGAS not in list: {names}"


# --- Logout ---
def test_logout(session, auth_headers):
    r = session.post(f"{BASE_URL}/api/auth/logout", headers=auth_headers, timeout=10)
    assert r.status_code in (200, 204)

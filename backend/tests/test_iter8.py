"""iter8 tests - MCX scrip resolve safety net + available_strikes response schema."""
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "http://localhost:8001").rstrip("/")
ADMIN_EMAIL = os.environ.get("TEST_ADMIN_EMAIL", "susheel@rachialgo.com")
ADMIN_PASSWORD = os.environ.get("TEST_ADMIN_PASSWORD", "")


@pytest.fixture(scope="module")
def admin_token():
    r = requests.post(f"{BASE_URL}/api/auth/login",
                      json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD}, timeout=15)
    assert r.status_code == 200, f"login failed {r.status_code}: {r.text}"
    tok = r.json().get("access_token")
    assert tok
    return tok


@pytest.fixture(scope="module")
def auth_headers(admin_token):
    return {"Authorization": f"Bearer {admin_token}"}


def test_health():
    r = requests.get(f"{BASE_URL}/api/health", timeout=10)
    assert r.status_code == 200
    d = r.json()
    assert d.get("scrip_loaded") is True, f"scrip_loaded={d.get('scrip_loaded')}"
    assert d.get("scheduler_running") is True, f"scheduler_running={d.get('scheduler_running')}"


@pytest.mark.parametrize("symbol", ["NATURALGAS", "CRUDEOIL", "NATGASMINI", "GOLD", "SILVER"])
def test_mcx_scrip_resolve_no_500_has_available_strikes(auth_headers, symbol):
    r = requests.get(f"{BASE_URL}/api/scrip/resolve",
                     params={"symbol": symbol, "option_type": "CE", "moneyness": "ATM"},
                     headers=auth_headers, timeout=30)
    assert r.status_code == 200, f"{symbol}: status={r.status_code} body={r.text[:400]}"
    d = r.json()
    assert "available_strikes" in d, f"{symbol}: available_strikes missing. keys={list(d.keys())}"
    assert isinstance(d["available_strikes"], list), f"{symbol}: available_strikes not list"
    # For MCX symbols with scrip master loaded, expect strikes to be found
    print(f"{symbol}: security_id={d.get('security_id')} strikes_count={len(d['available_strikes'])} keys={list(d.keys())}")


@pytest.mark.parametrize("symbol", ["NIFTY", "BANKNIFTY"])
def test_index_scrip_resolve_regression(auth_headers, symbol):
    r = requests.get(f"{BASE_URL}/api/scrip/resolve",
                     params={"symbol": symbol, "option_type": "CE", "moneyness": "ATM"},
                     headers=auth_headers, timeout=30)
    assert r.status_code == 200, f"{symbol}: {r.status_code} {r.text[:400]}"
    d = r.json()
    assert "available_strikes" in d, f"{symbol} missing available_strikes"
    print(f"{symbol}: security_id={d.get('security_id')} strikes_count={len(d['available_strikes'])}")


def test_broker_config_live_roundtrip(auth_headers):
    payload = {
        "client_id": "1110864931",
        "access_token": "test_token_xyz",
        "mode": "LIVE",
    }
    r = requests.post(f"{BASE_URL}/api/broker/config", json=payload,
                      headers=auth_headers, timeout=15)
    assert r.status_code == 200, r.text
    g = requests.get(f"{BASE_URL}/api/broker/config", headers=auth_headers, timeout=15)
    assert g.status_code == 200
    assert g.json().get("mode") == "LIVE"


def test_broker_runtime_ip(auth_headers):
    r = requests.get(f"{BASE_URL}/api/broker/runtime-ip", headers=auth_headers, timeout=15)
    assert r.status_code == 200, r.text
    d = r.json()
    assert "matches" in d, f"matches key missing: {d}"
    assert isinstance(d["matches"], bool)


def test_strategy_create_natgas(auth_headers):
    payload = {
        "name": "TEST_iter8_natgas",
        "symbol": "NATURALGAS",
        "option_type": "CE",
        "side": "BUY",
        "moneyness": "ATM",
        "expiry_type": "CURRENT",
        "total_qty": 3,
        "entry_price": 10.0,
        "target_gap": 2.0,
        "sl_type": "POINTS",
        "sl_value": 2.0,
    }
    r = requests.post(f"{BASE_URL}/api/strategy", json=payload,
                      headers=auth_headers, timeout=20)
    assert r.status_code == 200, f"{r.status_code}: {r.text[:400]}"
    d = r.json()
    sid = d.get("id") or d.get("_id")
    # Cleanup
    if sid:
        requests.delete(f"{BASE_URL}/api/strategy/{sid}", headers=auth_headers, timeout=10)

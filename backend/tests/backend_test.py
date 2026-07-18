"""Backend tests for Dhan Algo Console (iteration 2 — real Dhan creds).

These tests exercise REAL Dhan v2 endpoints using credentials seeded via
backend/.env. Where possible they avoid mutating the broker_config to dummy
values so that subsequent test runs and the running app continue to work.

NOTE: /broker/auto-token hits Dhan's TOTP endpoint (rate-limited). This file
calls it at most ONCE in a session-scoped test so it is safe to re-run.
"""
import os
import time
import pytest
import requests

BASE_URL = os.environ.get(
    "REACT_APP_BACKEND_URL",
    "https://nifty-auto-bot-1.preview.emergentagent.com",
).rstrip("/")
API = f"{BASE_URL}/api"


@pytest.fixture(scope="session")
def client():
    s = requests.Session()
    s.headers.update({"Content-Type": "application/json"})
    # Always reseed broker config from env so DB has REAL Dhan creds before tests run
    s.post(f"{API}/broker/reseed", timeout=15)
    return s


# ---------- Health ----------
class TestHealth:
    def test_root(self, client):
        r = client.get(f"{API}/")
        assert r.status_code == 200
        d = r.json()
        assert d["status"] == "ok"
        assert "service" in d

    def test_health(self, client):
        r = client.get(f"{API}/health")
        assert r.status_code == 200
        d = r.json()
        for k in ["mode", "kill_switch", "scrip_loaded", "client_id_set", "token_set"]:
            assert k in d
        assert d["client_id_set"] is True
        assert d["token_set"] is True


# ---------- Broker (new endpoints) ----------
class TestBrokerNew:
    def test_runtime_ip(self, client):
        r = client.get(f"{API}/broker/runtime-ip")
        assert r.status_code == 200
        d = r.json()
        for k in ("runtime_ip", "whitelisted_primary", "whitelisted_secondary", "matches"):
            assert k in d
        # runtime_ip should be a real IP string (not 'unknown')
        assert d["runtime_ip"] and d["runtime_ip"] != "unknown"
        # IPv6 whitelisted primary from env should be present
        assert ":" in d["whitelisted_primary"]
        # Pod outbound IPv4 should NOT match the IPv6 whitelist
        assert d["matches"] is False

    def test_reseed_real_creds(self, client):
        r = client.post(f"{API}/broker/reseed")
        assert r.status_code == 200
        assert r.json()["ok"] is True
        cfg = client.get(f"{API}/broker/config").json()
        assert cfg["dhan_client_id"] == "1110864931"
        assert cfg["access_token"].startswith("eyJ")
        assert cfg["totp_secret"]
        assert cfg["broker_pin"]

    def test_validate_real_token(self, client):
        # After reseed, real Dhan token should validate
        r = client.post(f"{API}/broker/validate")
        assert r.status_code == 200
        d = r.json()
        assert d["valid"] is True, f"Expected real token to validate but got: {d}"
        assert d.get("profile") is not None
        # Profile should mention dhanClientId
        prof = d["profile"]
        assert isinstance(prof, dict)


# ---------- Funds ----------
class TestFunds:
    def test_funds_real(self, client):
        r = client.get(f"{API}/funds")
        assert r.status_code == 200
        d = r.json()
        assert d["ok"] is True, f"Funds call failed: {d}"
        funds = d["funds"]
        assert isinstance(funds, dict)
        # Dhan returns availabelBalance (sic) — verify key exists
        assert (
            "availabelBalance" in funds or "availableBalance" in funds
        ), f"Funds missing balance key: {list(funds.keys())}"


# ---------- Scrip Resolve ----------
class TestScripRealToken:
    def test_resolve_nifty_atm_ce_auto(self, client):
        r = client.get(
            f"{API}/scrip/resolve",
            params={
                "symbol": "NIFTY",
                "moneyness": "ATM",
                "option_type": "CE",
                "strike_selection": "AUTO",
                "expiry_type": "CURRENT",
            },
        )
        assert r.status_code == 200
        d = r.json()
        assert d["symbol"] == "NIFTY"
        assert d["spot_ltp"] is not None and d["spot_ltp"] > 0, f"Spot LTP missing: {d}"
        # NIFTY around 24000 (well within 18k-32k sanity band)
        assert 15000 < d["spot_ltp"] < 35000
        assert d["strike"] > 0
        assert d["strike"] % 50 == 0  # NIFTY step 50
        assert d["security_id"]
        assert d["expiry"]
        assert d["trading_symbol"]
        assert d["lot_size"] > 0

    def test_resolve_banknifty_otm1_pe(self, client):
        r = client.get(
            f"{API}/scrip/resolve",
            params={
                "symbol": "BANKNIFTY",
                "moneyness": "OTM1",
                "option_type": "PE",
                "strike_selection": "AUTO",
                "expiry_type": "CURRENT",
            },
        )
        assert r.status_code == 200
        d = r.json()
        assert d["symbol"] == "BANKNIFTY"
        assert d["spot_ltp"] is not None and d["spot_ltp"] > 0, f"Spot LTP missing: {d}"
        assert d["strike"] > 0
        assert d["strike"] % 100 == 0  # BANKNIFTY step 100
        assert d["security_id"]
        assert d["trading_symbol"]
        # OTM1 PE => strike below spot
        assert d["strike"] < d["spot_ltp"]


# ---------- Strategy Deploy ----------
class TestStrategyDeploy:
    created_id = None

    def test_create(self, client):
        # Ensure PAPER mode + kill switch off
        client.post(f"{API}/broker/kill-switch", params={"enable": "false"})
        client.post(
            f"{API}/broker/config",
            json={
                "broker": "dhan",
                "dhan_client_id": os.environ.get("BROKER_CLIENT_ID", "1110864931"),
                "access_token": "_keepme",  # dummy — will be replaced via reseed below
                "mode": "PAPER",
            },
        )
        # Reseed to restore real token + ensure mode persists as PAPER
        client.post(f"{API}/broker/reseed")
        # Force PAPER mode (reseed leaves mode untouched here since field absent)
        cfg = client.get(f"{API}/broker/config").json()
        cfg["mode"] = "PAPER"
        client.post(f"{API}/broker/config", json=cfg)

        payload = {
            "name": "TEST_NiftyCE",
            "symbol": "NIFTY",
            "option_type": "CE",
            "moneyness": "ATM",
            "strike_selection": "MANUAL",
            "manual_strike": 24500,
            "entry_price": 100,
            "sl_points": 2,
            "t1": 110,
            "t2": 120,
            "t3": 130,
            "quantity": 4,
        }
        r = client.post(f"{API}/strategy", json=payload)
        assert r.status_code == 200
        d = r.json()
        assert d["name"] == "TEST_NiftyCE"
        assert "id" in d
        TestStrategyDeploy.created_id = d["id"]

    def test_deploy_paper(self, client):
        sid = TestStrategyDeploy.created_id
        assert sid
        r = client.post(f"{API}/strategy/{sid}/deploy")
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["status"] == "LIVE"
        assert isinstance(d["orders"], list) and len(d["orders"]) >= 1
        for o in d["orders"]:
            assert o["ok"] is True
            assert str(o["result"].get("orderId", "")).startswith("PAPER-")
            assert o["result"].get("paper") is True

    def test_cleanup(self, client):
        sid = TestStrategyDeploy.created_id
        if sid:
            client.delete(f"{API}/strategy/{sid}")


# ---------- Orders / Positions (real token, empty account) ----------
class TestOrdersPositions:
    def test_orders_real(self, client):
        r = client.get(f"{API}/orders")
        assert r.status_code == 200
        d = r.json()
        # Real token should authenticate; orders list expected empty for the account
        assert d["ok"] is True, f"Expected ok=True with real token: {d}"
        assert isinstance(d["orders"], list)

    def test_positions_real(self, client):
        r = client.get(f"{API}/positions")
        assert r.status_code == 200
        d = r.json()
        assert d["ok"] is True, f"Expected ok=True with real token: {d}"
        assert isinstance(d["positions"], list)


# ---------- Auto-token (REAL TOTP, run once) ----------
class TestAutoToken:
    def test_auto_token_generates_new(self, client):
        # Capture old token for comparison
        old_cfg = client.get(f"{API}/broker/config").json()
        old_token = old_cfg["access_token"]
        r = client.post(f"{API}/broker/auto-token", timeout=30)
        if r.status_code == 400 and "rate" in r.text.lower():
            pytest.skip(f"Auto-token rate-limited: {r.text}")
        assert r.status_code == 200, f"Auto-token failed: {r.status_code} {r.text}"
        d = r.json()
        assert d["ok"] is True
        assert d.get("expiryTime"), "Missing expiryTime in response"
        assert d.get("dhanClientName"), "Missing dhanClientName in response"
        # Verify token was actually rotated in DB
        new_cfg = client.get(f"{API}/broker/config").json()
        assert new_cfg["access_token"]
        assert new_cfg["access_token"] != old_token, "Token did not rotate"
        # Validate new token works against /profile
        time.sleep(1)
        v = client.post(f"{API}/broker/validate").json()
        assert v["valid"] is True, f"New token failed validation: {v}"


# ---------- Logs ----------
class TestLogs:
    def test_logs_present(self, client):
        r = client.get(f"{API}/logs")
        assert r.status_code == 200
        rows = r.json()
        assert isinstance(rows, list) and len(rows) > 0

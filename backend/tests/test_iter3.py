"""Iteration 3 backend tests:
- Health: scheduler_running, telegram_configured fields
- At-rest encryption (Fernet 'fer:v1:' prefix in raw Mongo, decrypted in API)
- /broker/auto-token rotates token & still encrypted
- /broker/reseed re-encrypts sensitive fields
- StrategyConfig entry_time / exit_time persistence
- /telegram/test 400 when not configured
- PAPER deploy still produces 3 super-order legs
"""
import os
import time
import pytest
import requests
from pymongo import MongoClient
from dotenv import load_dotenv

load_dotenv("/app/backend/.env")
load_dotenv("/app/frontend/.env", override=False)

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")
assert BASE_URL, "REACT_APP_BACKEND_URL not set"
API = f"{BASE_URL}/api"

MONGO = MongoClient(os.environ["MONGO_URL"])
DB = MONGO[os.environ["DB_NAME"]]
PREFIX = "fer:v1:"


@pytest.fixture(scope="session")
def client():
    s = requests.Session()
    s.headers.update({"Content-Type": "application/json"})
    s.post(f"{API}/broker/reseed", timeout=15)
    return s


# --- Health ---
class TestHealth3:
    def test_health_scheduler_and_telegram_keys(self, client):
        r = client.get(f"{API}/health")
        assert r.status_code == 200
        d = r.json()
        for k in ("scheduler_running", "telegram_configured", "mode", "kill_switch", "token_set"):
            assert k in d, f"missing {k}: {d}"
        assert d["scheduler_running"] is True, "scheduler not running"
        # No bot token in env => telegram not configured
        assert d["telegram_configured"] is False


# --- Encryption at rest ---
class TestEncryption:
    def test_raw_mongo_has_fer_prefix(self, client):
        # Force reseed first to ensure encryption applied
        r = client.post(f"{API}/broker/reseed")
        assert r.status_code == 200
        raw = DB.broker_config.find_one({"broker": "dhan"})
        assert raw is not None
        for f in ("access_token", "broker_pin", "totp_secret"):
            v = raw.get(f, "")
            assert v.startswith(PREFIX), f"{f} not encrypted: {v[:30]}"

    def test_api_returns_decrypted(self, client):
        cfg = client.get(f"{API}/broker/config").json()
        # API response must NOT contain 'fer:v1:' prefix
        for f in ("access_token", "broker_pin", "totp_secret"):
            v = cfg.get(f, "")
            assert not v.startswith(PREFIX), f"{f} returned still encrypted: {v[:30]}"
        # access_token should look like a JWT
        assert cfg["access_token"].startswith("eyJ")


# --- Reseed re-encrypts ---
class TestReseedRoundtrip:
    def test_reseed_then_validate(self, client):
        r = client.post(f"{API}/broker/reseed")
        assert r.status_code == 200
        # Verify encrypted at rest
        raw = DB.broker_config.find_one({"broker": "dhan"})
        assert raw["access_token"].startswith(PREFIX)
        # Validate must still succeed (decrypt round-trip works)
        v = client.post(f"{API}/broker/validate").json()
        assert v["valid"] is True, f"validate failed after reseed: {v}"


# --- Telegram /test endpoint ---
class TestTelegram:
    def test_test_without_config_returns_400(self, client):
        # Ensure telegram not configured
        cfg = client.get(f"{API}/broker/config").json()
        cfg["telegram_bot_token"] = ""
        cfg["telegram_chat_id"] = ""
        cfg["telegram_enabled"] = False
        client.post(f"{API}/broker/config", json=cfg)
        r = client.post(f"{API}/telegram/test")
        assert r.status_code == 400
        body = r.json()
        assert "detail" in body
        assert "telegram" in body["detail"].lower() or "not set" in body["detail"].lower()


# --- Strategy entry_time/exit_time fields persistence ---
class TestStrategyTimes:
    created_id = None

    def test_create_with_times(self, client):
        payload = {
            "name": "TEST_iter3_timed",
            "symbol": "NIFTY",
            "option_type": "CE",
            "strike_selection": "MANUAL",
            "manual_strike": 24500,
            "entry_price": 100,
            "sl_points": 2,
            "t1": 110, "t2": 120, "t3": 130,
            "quantity": 4,
            "entry_time": "09:16",
            "exit_time": "15:15",
            "status": "SCHEDULED",
        }
        r = client.post(f"{API}/strategy", json=payload)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["entry_time"] == "09:16"
        assert d["exit_time"] == "15:15"
        assert d["status"] == "SCHEDULED"
        TestStrategyTimes.created_id = d["id"]

    def test_persisted_in_list(self, client):
        sid = TestStrategyTimes.created_id
        rows = client.get(f"{API}/strategy").json()
        match = next((s for s in rows if s["id"] == sid), None)
        assert match is not None
        assert match["entry_time"] == "09:16"
        assert match["exit_time"] == "15:15"

    def test_cleanup(self, client):
        sid = TestStrategyTimes.created_id
        if sid:
            # Set status to DRAFT before delete to avoid being auto-deployed by scheduler
            client.delete(f"{API}/strategy/{sid}")


# --- PAPER deploy still produces 3 legs ---
class TestPaperDeploy3:
    sid = None

    def test_create_strategy(self, client):
        # Ensure PAPER mode
        cfg = client.get(f"{API}/broker/config").json()
        cfg["mode"] = "PAPER"
        cfg["kill_switch"] = False
        client.post(f"{API}/broker/config", json=cfg)
        r = client.post(f"{API}/strategy", json={
            "name": "TEST_iter3_paper",
            "symbol": "NIFTY",
            "option_type": "CE",
            "strike_selection": "MANUAL",
            "manual_strike": 24500,
            "entry_price": 100, "sl_points": 2,
            "t1": 110, "t2": 120, "t3": 130,
            "t1_qty_pct": 25, "t2_qty_pct": 25, "t3_qty_pct": 50,
            "quantity": 4,
        })
        assert r.status_code == 200
        TestPaperDeploy3.sid = r.json()["id"]

    def test_deploy_3_legs(self, client):
        sid = TestPaperDeploy3.sid
        r = client.post(f"{API}/strategy/{sid}/deploy")
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["status"] == "LIVE"
        assert len(d["orders"]) == 3
        labels = [o["leg"] for o in d["orders"]]
        assert labels == ["T1", "T2", "T3"]
        for o in d["orders"]:
            assert o["ok"] is True
            assert str(o["result"].get("orderId", "")).startswith("PAPER-")

    def test_logs_have_order_entries(self, client):
        sid = TestPaperDeploy3.sid
        rows = client.get(f"{API}/logs").json()
        order_logs = [r for r in rows if r["kind"] == "ORDER" and r.get("strategy_id") == sid]
        assert len(order_logs) >= 3

    def test_cleanup(self, client):
        if TestPaperDeploy3.sid:
            client.delete(f"{API}/strategy/{TestPaperDeploy3.sid}")

"""Iteration 4 multi-tenant SaaS backend tests.

Covers: auth register/login/me, billing status, admin stats, multi-tenant
isolation of broker_config + strategies, subscription gating (402), webhook
signature, public config, PWA assets.
"""
import os
import json
import time
import uuid
import pytest
import requests
from datetime import datetime, timezone, timedelta

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "http://localhost:8001").rstrip("/")
API = f"{BASE_URL}/api"

ADMIN_EMAIL = os.environ.get("TEST_ADMIN_EMAIL", "susheel@rachialgo.com")
ADMIN_PWD = os.environ.get("TEST_ADMIN_PASSWORD", "")
TEST_EMAIL = f"testuser_iter4_{uuid.uuid4().hex[:6]}@example.com"
TEST_PWD = "test12345"


def _auth(tok):
    return {"Authorization": f"Bearer {tok}", "Content-Type": "application/json"}


@pytest.fixture(scope="session")
def admin_token():
    r = requests.post(f"{API}/auth/login", json={"email": ADMIN_EMAIL, "password": ADMIN_PWD}, timeout=15)
    assert r.status_code == 200, f"Admin login failed: {r.status_code} {r.text}"
    d = r.json()
    assert d["user"]["role"] == "admin"
    return d["access_token"]


@pytest.fixture(scope="session")
def test_user():
    r = requests.post(f"{API}/auth/register", json={
        "email": TEST_EMAIL, "password": TEST_PWD, "name": "Iter4 Tester", "phone": "9999999999"
    }, timeout=15)
    assert r.status_code == 200, f"Register failed: {r.status_code} {r.text}"
    d = r.json()
    assert d["user"]["email"] == TEST_EMAIL
    assert d["user"]["role"] == "user"
    assert d["user"]["trial_ends_at"]
    assert "access_token" in d
    return d


# ---------- Public ----------
class TestPublic:
    def test_root(self):
        r = requests.get(f"{API}/")
        assert r.status_code == 200
        assert r.json()["status"] == "ok"

    def test_public_config(self):
        r = requests.get(f"{API}/config/public")
        assert r.status_code == 200
        d = r.json()
        assert d["subscription_price_inr"] == 1000
        assert d["trial_days"] == 7
        assert d["razorpay_configured"] is False

    def test_manifest(self):
        r = requests.get(f"{BASE_URL}/manifest.json")
        assert r.status_code == 200
        m = r.json()
        assert m["name"] == "Rachi Algo Console"
        icons = [i["sizes"] for i in m["icons"]]
        assert "192x192" in icons and "512x512" in icons

    def test_sw_and_icons(self):
        for path in ["/sw.js", "/icon-192.png", "/icon-512.png"]:
            r = requests.get(f"{BASE_URL}{path}")
            assert r.status_code == 200, f"{path} -> {r.status_code}"


# ---------- Auth ----------
class TestAuth:
    def test_admin_login_ok(self, admin_token):
        r = requests.get(f"{API}/auth/me", headers=_auth(admin_token))
        assert r.status_code == 200
        d = r.json()
        assert d["user"]["email"] == ADMIN_EMAIL
        assert d["user"]["role"] == "admin"
        assert d["subscribed"] is True

    def test_register_returns_trial(self, test_user):
        assert test_user["subscribed"] is True  # in trial
        trial_end = test_user["user"]["trial_ends_at"]
        assert trial_end
        ends = datetime.fromisoformat(trial_end.replace("Z", "+00:00"))
        assert ends > datetime.now(timezone.utc) + timedelta(days=6)

    def test_duplicate_register_fails(self, test_user):
        r = requests.post(f"{API}/auth/register", json={"email": TEST_EMAIL, "password": TEST_PWD})
        assert r.status_code == 400

    def test_login_bad_password(self):
        r = requests.post(f"{API}/auth/login", json={"email": TEST_EMAIL, "password": "wrong"})
        assert r.status_code == 401

    def test_login_success(self, test_user):
        r = requests.post(f"{API}/auth/login", json={"email": TEST_EMAIL, "password": TEST_PWD})
        assert r.status_code == 200
        assert r.json()["user"]["email"] == TEST_EMAIL

    def test_me_without_token(self):
        r = requests.get(f"{API}/auth/me")
        assert r.status_code == 401

    def test_bcrypt_hash_format(self):
        # Hash format check via login flow (bcrypt $2b$)
        from pymongo import MongoClient
        c = MongoClient(os.environ.get("MONGO_URL", "mongodb://localhost:27017"))
        user = c[os.environ.get("DB_NAME", "test_database")].users.find_one({"email": ADMIN_EMAIL})
        assert user and user["password_hash"].startswith("$2b$")


# ---------- Billing ----------
class TestBilling:
    def test_status_test_user(self, test_user):
        r = requests.get(f"{API}/billing/status", headers=_auth(test_user["access_token"]))
        assert r.status_code == 200
        d = r.json()
        assert d["price_inr"] == 1000
        assert d["razorpay_configured"] is False
        assert d["in_trial"] is True
        assert d["subscribed"] is True

    def test_subscribe_503(self, test_user):
        r = requests.post(f"{API}/billing/subscribe", headers=_auth(test_user["access_token"]))
        assert r.status_code == 503

    def test_webhook_invalid_sig(self):
        r = requests.post(f"{API}/billing/webhook", data=json.dumps({"event": "test"}),
                          headers={"x-razorpay-signature": "bad", "Content-Type": "application/json"})
        assert r.status_code == 400


# ---------- Admin ----------
class TestAdmin:
    def test_non_admin_403(self, test_user):
        r = requests.get(f"{API}/admin/stats", headers=_auth(test_user["access_token"]))
        assert r.status_code == 403

    def test_admin_stats(self, admin_token):
        r = requests.get(f"{API}/admin/stats", headers=_auth(admin_token))
        assert r.status_code == 200
        d = r.json()
        assert "total_users" in d and d["total_users"] >= 1
        assert "mrr_inr" in d and isinstance(d["mrr_inr"], int)
        assert isinstance(d["users"], list)


# ---------- Multi-tenancy ----------
class TestIsolation:
    def test_broker_config_isolated(self, admin_token, test_user):
        admin_cfg = requests.get(f"{API}/broker/config", headers=_auth(admin_token)).json()
        user_cfg = requests.get(f"{API}/broker/config", headers=_auth(test_user["access_token"])).json()
        assert admin_cfg["dhan_client_id"] == "1110864931"
        assert user_cfg["dhan_client_id"] == ""  # new user, empty
        assert user_cfg["access_token"] == ""

    def test_strategies_isolated(self, admin_token, test_user):
        utok = test_user["access_token"]
        # Create a strategy as test_user
        payload = {"name": "TEST_iter4_user_strat", "symbol": "NIFTY", "quantity": 1}
        r = requests.post(f"{API}/strategy", json=payload, headers=_auth(utok))
        assert r.status_code == 200
        sid = r.json()["id"]
        assert r.json()["user_id"] == test_user["user"]["id"]

        # User sees own strategy
        rows = requests.get(f"{API}/strategy", headers=_auth(utok)).json()
        assert any(s["id"] == sid for s in rows)

        # Admin does NOT see user's strategy
        admin_rows = requests.get(f"{API}/strategy", headers=_auth(admin_token)).json()
        assert not any(s["id"] == sid for s in admin_rows)

        # Cleanup
        requests.delete(f"{API}/strategy/{sid}", headers=_auth(utok))


# ---------- Subscription gating ----------
class TestGating:
    def test_deploy_blocked_after_trial_expiry(self, test_user):
        """Expire trial via direct DB mutation, then deploy should return 402."""
        from pymongo import MongoClient
        c = MongoClient(os.environ.get("MONGO_URL", "mongodb://localhost:27017"))
        db = c[os.environ.get("DB_NAME", "test_database")]
        uid = test_user["user"]["id"]
        utok = test_user["access_token"]

        # Create a strategy while still in trial
        r = requests.post(f"{API}/strategy", json={"name": "TEST_gated", "symbol": "NIFTY", "quantity": 1},
                          headers=_auth(utok))
        assert r.status_code == 200
        sid = r.json()["id"]

        # Expire trial
        past = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
        db.users.update_one({"id": uid}, {"$set": {"trial_ends_at": past, "subscription_active": False}})

        # billing status should now show not subscribed
        s = requests.get(f"{API}/billing/status", headers=_auth(utok)).json()
        assert s["subscribed"] is False
        assert s["in_trial"] is False

        # Deploy should 402
        r2 = requests.post(f"{API}/strategy/{sid}/deploy", headers=_auth(utok))
        assert r2.status_code == 402

        # Broker config POST (gated_user) also 402
        r3 = requests.post(f"{API}/broker/config", headers=_auth(utok),
                           json={"broker": "dhan", "mode": "PAPER"})
        assert r3.status_code == 402

        # Restore trial for other tests (not strictly necessary but clean)
        future = (datetime.now(timezone.utc) + timedelta(days=7)).isoformat()
        db.users.update_one({"id": uid}, {"$set": {"trial_ends_at": future}})

        # Cleanup
        requests.delete(f"{API}/strategy/{sid}", headers=_auth(utok))


# ---------- Admin flows (real Dhan) ----------
class TestAdminBroker:
    def test_admin_validate(self, admin_token):
        r = requests.post(f"{API}/broker/validate", headers=_auth(admin_token), timeout=20)
        assert r.status_code == 200
        # May be valid or DH-905 — just check contract
        d = r.json()
        assert "valid" in d

    def test_admin_paper_deploy(self, admin_token):
        # Ensure PAPER mode + kill off
        cfg = requests.get(f"{API}/broker/config", headers=_auth(admin_token)).json()
        cfg["mode"] = "PAPER"
        cfg["kill_switch"] = False
        r = requests.post(f"{API}/broker/config", headers=_auth(admin_token), json=cfg)
        assert r.status_code == 200

        payload = {
            "name": "TEST_iter4_paper", "symbol": "NIFTY", "option_type": "CE",
            "strike_selection": "MANUAL", "manual_strike": 24500,
            "entry_price": 100, "sl_points": 2, "t1": 110, "t2": 120, "t3": 130,
            "quantity": 4,
        }
        r = requests.post(f"{API}/strategy", headers=_auth(admin_token), json=payload)
        assert r.status_code == 200
        sid = r.json()["id"]

        r = requests.post(f"{API}/strategy/{sid}/deploy", headers=_auth(admin_token), timeout=30)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["status"] == "LIVE"
        assert len(d["orders"]) >= 1
        assert all(o["result"].get("paper") for o in d["orders"])

        # deploy-all shouldn't crash
        r = requests.post(f"{API}/strategy/deploy-all", headers=_auth(admin_token), timeout=60)
        assert r.status_code == 200
        assert "deployed" in r.json()

        requests.delete(f"{API}/strategy/{sid}", headers=_auth(admin_token))


# ---------- Cleanup test user ----------
def test_zzz_cleanup_test_user():
    from pymongo import MongoClient
    c = MongoClient(os.environ.get("MONGO_URL", "mongodb://localhost:27017"))
    db = c[os.environ.get("DB_NAME", "test_database")]
    db.users.delete_one({"email": TEST_EMAIL})
    db.strategies.delete_many({"name": {"$regex": "^TEST_iter4"}})

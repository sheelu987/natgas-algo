"""Iteration 6 tests: lot-size verification, mode persistence, telegram helpers."""
import os
import asyncio
import pytest
import requests

BASE = "http://localhost:8001"
ADMIN_EMAIL = os.environ.get("TEST_ADMIN_EMAIL", "susheel@rachialgo.com")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")

EXPECTED_LOTS = {
    "NIFTY": 65, "BANKNIFTY": 30, "FINNIFTY": 65, "MIDCPNIFTY": 120,
    "SENSEX": 20, "BANKEX": 30,
    "NATURALGAS": 1, "CRUDEOIL": 1,
    "RELIANCE": 250, "HDFCBANK": 550, "TCS": 175, "INFY": 400, "ICICIBANK": 700,
}


@pytest.fixture(scope="module")
def token():
    r = requests.post(f"{BASE}/api/auth/login",
                      json={"email": ADMIN_EMAIL, "password": ADMIN_PW},
                      timeout=15)
    assert r.status_code == 200, f"login failed: {r.status_code} {r.text}"
    return r.json()["access_token"]


@pytest.fixture(scope="module")
def h(token):
    return {"Authorization": f"Bearer {token}"}


def test_health():
    r = requests.get(f"{BASE}/api/health", timeout=10)
    assert r.status_code == 200
    d = r.json()
    assert d.get("scrip_loaded") is True
    assert d.get("scheduler_running") is True


def test_lot_sizes(h):
    r = requests.get(f"{BASE}/api/scrip/symbols", headers=h, timeout=15)
    assert r.status_code == 200, r.text
    data = r.json()
    # Response may be {"symbols": {...}} or dict directly
    symbols = data.get("symbols", data) if isinstance(data, dict) else data
    mismatches = []
    for sym, expected in EXPECTED_LOTS.items():
        entry = symbols.get(sym)
        assert entry is not None, f"{sym} missing from /api/scrip/symbols"
        actual = entry.get("lot_size")
        if actual != expected:
            mismatches.append(f"{sym}: expected {expected}, got {actual}")
    assert not mismatches, "Lot size mismatches: " + "; ".join(mismatches)


def test_mode_persistence_live_then_paper(h):
    # Set LIVE
    r1 = requests.post(f"{BASE}/api/broker/config", headers=h,
                       json={"mode": "LIVE"}, timeout=15)
    assert r1.status_code == 200, f"POST LIVE failed: {r1.status_code} {r1.text}"
    r2 = requests.get(f"{BASE}/api/broker/config", headers=h, timeout=10)
    assert r2.status_code == 200
    assert r2.json().get("mode") == "LIVE", f"expected LIVE, got {r2.json()}"

    # Set PAPER
    r3 = requests.post(f"{BASE}/api/broker/config", headers=h,
                       json={"mode": "PAPER"}, timeout=15)
    assert r3.status_code == 200, r3.text
    r4 = requests.get(f"{BASE}/api/broker/config", headers=h, timeout=10)
    assert r4.status_code == 200
    assert r4.json().get("mode") == "PAPER", f"expected PAPER, got {r4.json()}"


def test_telegram_helpers_import():
    from server import _deploy_one_for_user, _exit_one_for_user, _set_mode_for_user  # noqa
    assert callable(_deploy_one_for_user)
    assert callable(_exit_one_for_user)
    assert callable(_set_mode_for_user)


def test_telegram_bot_ctor_kwargs():
    import inspect
    from services.telegram_bot import TelegramBot
    sig = inspect.signature(TelegramBot.__init__)
    for kw in ("deploy_one_fn", "exit_one_fn", "set_mode_fn"):
        assert kw in sig.parameters, f"missing kwarg {kw}"


def test_set_mode_for_user_updates_db():
    """Call _set_mode_for_user programmatically and verify DB write."""
    from server import _set_mode_for_user, db
    import asyncio

    async def _run():
        # Find admin user id
        user = await db.users.find_one({"email": ADMIN_EMAIL})
        assert user is not None, "admin user not found"
        uid = user.get("id") or str(user.get("_id"))

        # Set to LIVE
        res_live = await _set_mode_for_user(uid, "LIVE")
        cfg = await db.broker_config.find_one({"user_id": uid})
        assert cfg is not None
        assert cfg.get("mode") == "LIVE", f"expected LIVE in DB, got {cfg.get('mode')}"

        # Set back to PAPER
        res_paper = await _set_mode_for_user(uid, "PAPER")
        cfg2 = await db.broker_config.find_one({"user_id": uid})
        assert cfg2.get("mode") == "PAPER", f"expected PAPER in DB, got {cfg2.get('mode')}"
        return res_live, res_paper

    asyncio.run(_run())

"""
Iteration 7 tests:
- Verify /api/broker/runtime-ip returns proper `matches` boolean under
  match / no-match / empty / unknown / whitespace-quoted STATIC_IP scenarios.
- Regression: /api/health, /api/auth/login for admin, /api/broker/config LIVE round-trip.
"""
import os
import sys
import asyncio
import subprocess
import time
import requests
import pytest
from unittest.mock import patch, AsyncMock, MagicMock

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL") or "https://nifty-auto-bot-1.preview.emergentagent.com"
BASE_URL = BASE_URL.rstrip("/")

ADMIN_EMAIL = os.environ.get("TEST_ADMIN_EMAIL", "susheel@rachialgo.com")
ADMIN_PASSWORD = os.environ.get("TEST_ADMIN_PASSWORD", "")

# Add backend to path for direct import of runtime_ip
sys.path.insert(0, "/app/backend")


# ---------- Live endpoint smoke ----------
class TestRuntimeIpEndpointLive:
    def test_returns_expected_shape_and_boolean_matches(self):
        r = requests.get(f"{BASE_URL}/api/broker/runtime-ip", timeout=10)
        assert r.status_code == 200
        data = r.json()
        for k in ("runtime_ip", "whitelisted_primary", "whitelisted_secondary", "matches"):
            assert k in data, f"missing key {k}"
        assert isinstance(data["matches"], bool)
        # Quotes stripped from env
        assert '"' not in data["whitelisted_primary"]
        assert "'" not in data["whitelisted_primary"]
        # Currently pod ip != user's VPS whitelisted ip -> false
        if data["runtime_ip"] and data["runtime_ip"] != "unknown" and data["runtime_ip"] != data["whitelisted_primary"]:
            assert data["matches"] is False


# ---------- Direct unit tests on runtime_ip() with monkeypatching ----------
class TestRuntimeIpUnit:
    """Call server.runtime_ip() directly, mocking ipify + env vars."""

    def _call(self, fake_ip, primary, secondary=""):
        import server as srv
        # Patch env vars
        env_patch = {"STATIC_IP": primary, "SECONDARY_STATIC_IP": secondary}
        with patch.dict(os.environ, env_patch, clear=False):
            # Mock httpx.AsyncClient context manager
            mock_resp = MagicMock()
            mock_resp.status_code = 200
            mock_resp.json.return_value = {"ip": fake_ip}
            mock_client = MagicMock()
            mock_client.get = AsyncMock(return_value=mock_resp)
            mock_ctx = MagicMock()
            mock_ctx.__aenter__ = AsyncMock(return_value=mock_client)
            mock_ctx.__aexit__ = AsyncMock(return_value=None)
            with patch("server.httpx.AsyncClient", return_value=mock_ctx):
                return asyncio.get_event_loop().run_until_complete(srv.runtime_ip()) \
                    if False else asyncio.new_event_loop().run_until_complete(srv.runtime_ip())

    def test_match_true_when_ipify_equals_primary(self):
        res = self._call("1.2.3.4", "1.2.3.4")
        assert res["matches"] is True
        assert res["runtime_ip"] == "1.2.3.4"
        assert res["whitelisted_primary"] == "1.2.3.4"

    def test_match_true_when_ipify_equals_secondary(self):
        res = self._call("5.6.7.8", "1.2.3.4", "5.6.7.8")
        assert res["matches"] is True
        assert res["whitelisted_secondary"] == "5.6.7.8"

    def test_no_match_different_ips(self):
        res = self._call("104.198.214.223", "69.164.244.18")
        assert res["matches"] is False

    def test_no_match_empty_primary(self):
        res = self._call("1.2.3.4", "")
        assert res["matches"] is False
        assert res["whitelisted_primary"] == ""

    def test_whitespace_and_quotes_stripped(self):
        # STATIC_IP set with surrounding whitespace, single & double quotes
        res = self._call("1.2.3.4", '  "1.2.3.4" ')
        assert res["whitelisted_primary"] == "1.2.3.4"
        assert res["matches"] is True

    def test_single_quotes_stripped(self):
        res = self._call("9.9.9.9", "'9.9.9.9'")
        assert res["whitelisted_primary"] == "9.9.9.9"
        assert res["matches"] is True

    def test_no_match_when_runtime_unknown(self):
        # Simulate ipify failure by making httpx raise
        import server as srv
        with patch.dict(os.environ, {"STATIC_IP": "1.2.3.4", "SECONDARY_STATIC_IP": ""}, clear=False):
            mock_ctx = MagicMock()
            mock_ctx.__aenter__ = AsyncMock(side_effect=Exception("network down"))
            mock_ctx.__aexit__ = AsyncMock(return_value=None)
            with patch("server.httpx.AsyncClient", return_value=mock_ctx):
                res = asyncio.new_event_loop().run_until_complete(srv.runtime_ip())
        assert res["runtime_ip"] == "unknown"
        assert res["matches"] is False

    def test_no_match_when_primary_empty_even_if_runtime_empty(self):
        # both empty strings should not accidentally match (guard against "" == "")
        import server as srv
        with patch.dict(os.environ, {"STATIC_IP": "", "SECONDARY_STATIC_IP": ""}, clear=False):
            mock_resp = MagicMock()
            mock_resp.status_code = 200
            mock_resp.json.return_value = {"ip": ""}
            mock_client = MagicMock(); mock_client.get = AsyncMock(return_value=mock_resp)
            mock_ctx = MagicMock()
            mock_ctx.__aenter__ = AsyncMock(return_value=mock_client)
            mock_ctx.__aexit__ = AsyncMock(return_value=None)
            with patch("server.httpx.AsyncClient", return_value=mock_ctx):
                res = asyncio.new_event_loop().run_until_complete(srv.runtime_ip())
        assert res["matches"] is False


# ---------- Regression ----------
class TestRegression:
    def test_health(self):
        r = requests.get(f"{BASE_URL}/api/health", timeout=10)
        assert r.status_code == 200
        d = r.json()
        assert d["status"] == "ok"
        assert d["scrip_loaded"] is True
        assert d["scheduler_running"] is True

    def test_admin_login(self):
        r = requests.post(f"{BASE_URL}/api/auth/login",
                          json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
                          timeout=10)
        assert r.status_code == 200
        d = r.json()
        assert "access_token" in d and len(d["access_token"]) > 20
        assert d["user"]["email"] == ADMIN_EMAIL

    def test_broker_config_live_roundtrip(self):
        s = requests.Session()
        r = s.post(f"{BASE_URL}/api/auth/login",
                   json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD}, timeout=10)
        token = r.json()["access_token"]
        h = {"Authorization": f"Bearer {token}"}
        # get current
        cur = s.get(f"{BASE_URL}/api/broker/config", headers=h, timeout=10).json()
        cur["mode"] = "LIVE"
        save = s.post(f"{BASE_URL}/api/broker/config", headers=h, json=cur, timeout=10)
        assert save.status_code == 200, save.text
        got = s.get(f"{BASE_URL}/api/broker/config", headers=h, timeout=10).json()
        assert got["mode"] == "LIVE"

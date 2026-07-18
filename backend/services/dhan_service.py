"""Dhan HQ v2 REST API wrapper.

Docs: https://dhanhq.co/docs/v2/
All calls are async via httpx.
"""
from __future__ import annotations
import httpx
import logging
from typing import Any, Tuple

BASE = "https://api.dhan.co/v2"
logger = logging.getLogger("dhan")


class DhanService:
    def __init__(self, client_id: str, access_token: str, timeout: float = 15.0):
        self.client_id = (client_id or "").strip()
        self.access_token = (access_token or "").strip()
        self.timeout = timeout

    def _headers(self) -> dict:
        return {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "access-token": self.access_token,
            "client-id": self.client_id,
        }

    async def _request(self, method: str, path: str, json: Any = None) -> Tuple[bool, Any]:
        if not self.access_token or not self.client_id:
            return False, {"error": "credentials-missing"}
        url = f"{BASE}{path}"
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as c:
                r = await c.request(method, url, headers=self._headers(), json=json)
            if r.status_code >= 400:
                try:
                    body = r.json()
                except Exception:
                    body = {"text": r.text}
                logger.warning(f"{method} {path} -> {r.status_code} {body}")
                return False, {"status": r.status_code, **(body if isinstance(body, dict) else {"body": body})}
            try:
                return True, r.json()
            except Exception:
                return True, {"raw": r.text}
        except Exception as e:
            logger.exception("dhan request error")
            return False, {"error": str(e)}

    # ----- Auth / Profile -----
    async def get_profile(self):
        return await self._request("GET", "/profile")

    # ----- Super Order -----
    async def place_super_order(self, body: dict):
        return await self._request("POST", "/super/orders", json=body)

    async def place_slice_order(self, body: dict):
        """Place a slice order for large quantities (>freeze qty).
        This is used when order quantity exceeds exchange freeze limit.
        Dhan automatically splits the order into multiple smaller orders."""
        return await self._request("POST", "/slice/orders", json=body)

    async def modify_super_order(self, order_id: str, body: dict):
        return await self._request("PUT", f"/super/orders/{order_id}", json=body)

    async def cancel_super_order(self, order_id: str, leg: str = "ENTRY_LEG"):
        return await self._request("DELETE", f"/super/orders/{order_id}/{leg}")

    async def list_super_orders(self):
        return await self._request("GET", "/super/orders")

    # ----- Positions / Funds -----
    async def get_positions(self):
        return await self._request("GET", "/positions")

    async def get_funds(self):
        return await self._request("GET", "/fundlimit")

    # ----- Market data (LTP) -----
    async def get_spot_ltp(self, segment: str, security_id: str | int) -> float | None:
        if not security_id:
            return None
        body = {segment: [int(security_id)]}
        # Try LTP first (live)
        ok, data = await self._request("POST", "/marketfeed/ltp", json=body)
        if ok:
            try:
                price = float(data["data"][segment][str(security_id)]["last_price"])
                if price > 0:
                    return price
            except Exception:
                pass
        # Fallback: previous close from historical (works even when market is shut)
        from datetime import date, timedelta
        today = date.today()
        from_d = (today - timedelta(days=10)).isoformat()
        to_d = today.isoformat()
        # Map segment -> Dhan historical `instrument` type
        if segment == "IDX_I":
            instrument = "INDEX"
        elif segment.endswith("_EQ"):
            instrument = "EQUITY"
        elif segment == "MCX_COMM":
            instrument = "FUTCOM"   # MCX commodity futures
        else:
            instrument = "FUTIDX"   # NSE/BSE index futures
        ok2, hist = await self._request(
            "POST",
            "/charts/historical",
            json={
                "securityId": str(security_id),
                "exchangeSegment": segment,
                "instrument": instrument,
                "fromDate": from_d,
                "toDate": to_d,
            },
        )
        if ok2:
            try:
                closes = hist.get("close") or []
                if closes:
                    return float(closes[-1])
            except Exception:
                pass
        return None

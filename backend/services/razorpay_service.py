"""Razorpay subscription wrapper."""
from __future__ import annotations
import os
import hmac
import hashlib
import logging
from typing import Tuple, Any
import httpx

logger = logging.getLogger("razorpay")

BASE = "https://api.razorpay.com/v1"


class RazorpayService:
    def __init__(self):
        self.key_id = os.environ.get("RAZORPAY_KEY_ID", "")
        self.key_secret = os.environ.get("RAZORPAY_KEY_SECRET", "")
        self.plan_id = os.environ.get("RAZORPAY_PLAN_ID", "")
        self.webhook_secret = os.environ.get("RAZORPAY_WEBHOOK_SECRET", "")

    def is_configured(self) -> bool:
        return bool(self.key_id and self.key_secret)

    async def _request(self, method: str, path: str, json: Any = None) -> Tuple[bool, Any]:
        if not self.is_configured():
            return False, {"error": "razorpay-not-configured"}
        try:
            async with httpx.AsyncClient(auth=(self.key_id, self.key_secret), timeout=15) as c:
                r = await c.request(method, f"{BASE}{path}", json=json)
            if r.status_code >= 400:
                return False, r.json() if r.headers.get("content-type", "").startswith("application/json") else {"text": r.text}
            return True, r.json()
        except Exception as e:
            logger.exception("razorpay error")
            return False, {"error": str(e)}

    async def create_or_get_plan(self, price_inr: int) -> Tuple[bool, str]:
        """Use pre-configured plan_id from env if set; otherwise create one."""
        if self.plan_id:
            return True, self.plan_id
        ok, data = await self._request("POST", "/plans", json={
            "period": "monthly",
            "interval": 1,
            "item": {"name": "Rachi Algo Console", "amount": price_inr * 100, "currency": "INR"},
        })
        if ok:
            return True, data["id"]
        return False, str(data)

    async def create_subscription(self, plan_id: str, total_count: int = 12, trial_days: int = 7, notes: dict | None = None) -> Tuple[bool, dict]:
        from datetime import datetime, timezone, timedelta
        start_at = int((datetime.now(timezone.utc) + timedelta(days=trial_days)).timestamp())
        body = {
            "plan_id": plan_id,
            "total_count": total_count,
            "customer_notify": 1,
            "start_at": start_at,
            "notes": notes or {},
        }
        return await self._request("POST", "/subscriptions", json=body)

    async def fetch_subscription(self, sub_id: str) -> Tuple[bool, dict]:
        return await self._request("GET", f"/subscriptions/{sub_id}")

    async def cancel_subscription(self, sub_id: str) -> Tuple[bool, dict]:
        return await self._request("POST", f"/subscriptions/{sub_id}/cancel", json={"cancel_at_cycle_end": 0})

    def verify_webhook(self, payload: bytes, signature: str) -> bool:
        if not self.webhook_secret:
            return False
        expected = hmac.new(self.webhook_secret.encode(), payload, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, signature or "")

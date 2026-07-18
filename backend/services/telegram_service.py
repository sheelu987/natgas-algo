"""Outbound Telegram alerts via Bot API (no SDK).

Stores bot_token + chat_id in BrokerConfig (or separately). Sends a one-shot
HTTP POST to https://api.telegram.org/bot<TOKEN>/sendMessage
"""
from __future__ import annotations
import httpx
import logging
from typing import Optional

logger = logging.getLogger("telegram")


class TelegramService:
    def __init__(self, bot_token: str = "", chat_id: str = ""):
        self.bot_token = (bot_token or "").strip()
        self.chat_id = (chat_id or "").strip()

    def is_configured(self) -> bool:
        return bool(self.bot_token and self.chat_id)

    async def send(self, message: str, parse_mode: str = "HTML") -> tuple[bool, dict]:
        if not self.is_configured():
            return False, {"error": "telegram-not-configured"}
        url = f"https://api.telegram.org/bot{self.bot_token}/sendMessage"
        payload = {
            "chat_id": self.chat_id,
            "text": message[:4000],
            "parse_mode": parse_mode,
            "disable_web_page_preview": True,
        }
        try:
            async with httpx.AsyncClient(timeout=10) as c:
                r = await c.post(url, json=payload)
            if r.status_code == 200 and r.json().get("ok"):
                return True, r.json()
            logger.warning(f"telegram send failed: {r.status_code} {r.text[:200]}")
            return False, {"status": r.status_code, "body": r.text[:300]}
        except Exception as e:
            logger.exception("telegram error")
            return False, {"error": str(e)}

    async def test(self) -> tuple[bool, dict]:
        return await self.send("✅ <b>Rachi Algo Console</b> connected.\nThis is a test alert.")

"""Telegram bot inbound command handler.

Listens for /status, /pnl, /kill, /deployall, /exitall, /token commands
via long polling. Only responds to chat_ids registered in DB.
"""
from __future__ import annotations
import httpx
import asyncio
import logging

logger = logging.getLogger("tg_bot")


class TelegramBot:
    def __init__(self, db, deploy_all_fn, kill_switch_fn, pnl_fn, auto_token_fn, get_chat_user_fn,
                 deploy_one_fn=None, exit_one_fn=None, set_mode_fn=None):
        self.db = db
        self.deploy_all_fn = deploy_all_fn
        self.kill_switch_fn = kill_switch_fn
        self.pnl_fn = pnl_fn
        self.auto_token_fn = auto_token_fn
        self.get_chat_user_fn = get_chat_user_fn  # async (chat_id) -> user dict | None
        self.deploy_one_fn = deploy_one_fn   # async (user_id, strategy_id) -> dict
        self.exit_one_fn = exit_one_fn       # async (user_id, strategy_id) -> dict
        self.set_mode_fn = set_mode_fn       # async (user_id, "LIVE"|"PAPER") -> dict
        self._task: asyncio.Task | None = None
        self._stopping = False
        self._offsets: dict[str, int] = {}  # per-bot-token offset

    async def _api(self, token: str, method: str, params: dict = None, timeout: int = 35):
        url = f"https://api.telegram.org/bot{token}/{method}"
        try:
            async with httpx.AsyncClient(timeout=timeout + 5) as c:
                r = await c.get(url, params=params or {})
            if r.status_code == 200:
                return r.json()
        except Exception:
            pass
        return None

    async def _send(self, token: str, chat_id: str, text: str):
        await self._api(token, "sendMessage", {"chat_id": chat_id, "text": text[:4000], "parse_mode": "HTML"}, timeout=10)

    async def _handle_cmd(self, token: str, chat_id: str, text: str, user: dict):
        parts = text.strip().split()
        cmd = parts[0].lower()
        arg = " ".join(parts[1:]).strip() if len(parts) > 1 else ""
        if cmd == "/start":
            await self._send(token, chat_id, (
                f"🤖 <b>Rachi Algo Console Bot</b>\n\n"
                f"<b>Info</b>\n/status — Engine + mode\n/pnl — Live P&amp;L\n/strategies — List strategies\n\n"
                f"<b>Trading</b>\n/live — Switch to LIVE mode\n/paper — Switch to PAPER mode\n"
                f"/deploy &lt;name&gt; — Deploy 1 strategy\n/exit &lt;name&gt; — Square-off 1 strategy\n"
                f"/deployall — Deploy all DRAFT strategies\n/exitall — KILL SWITCH (cancel all)\n\n"
                f"<b>Maintenance</b>\n/token — Refresh Dhan token via TOTP\n\n"
                f"User: {user['email']}"
            ))
        elif cmd == "/status":
            cfg_doc = await self.db.broker_config.find_one({"user_id": user["id"]}, {"_id": 0})
            mode = cfg_doc.get("mode", "PAPER") if cfg_doc else "PAPER"
            ks = cfg_doc.get("kill_switch", False) if cfg_doc else False
            count_strats = await self.db.strategies.count_documents({"user_id": user["id"]})
            count_live = await self.db.strategies.count_documents({"user_id": user["id"], "status": "LIVE"})
            await self._send(token, chat_id, f"📊 <b>Status</b>\nMode: <b>{mode}</b>{' 🔴' if mode == 'LIVE' else ' 📝'}\nKill Switch: {'ON 🛑' if ks else 'OFF 🟢'}\nStrategies: {count_strats}\nLive: {count_live}")
        elif cmd == "/pnl":
            try:
                pnl_data = await self.pnl_fn(user["id"])
                await self._send(token, chat_id, f"💰 <b>P&amp;L</b>\nRealized: ₹{pnl_data['realized']:.2f}\nUnrealized: ₹{pnl_data['unrealized']:.2f}\nTotal: ₹{pnl_data['total']:.2f}\nPositions: {pnl_data['count']}\nFunds Avail: ₹{pnl_data['funds']:.2f}")
            except Exception as e:
                await self._send(token, chat_id, f"❌ {e}")
        elif cmd == "/strategies":
            rows = await self.db.strategies.find({"user_id": user["id"]}, {"_id": 0, "id": 1, "name": 1, "symbol": 1, "option_type": 1, "side": 1, "status": 1}).to_list(50)
            if not rows:
                await self._send(token, chat_id, "📋 No strategies. Create one from the web app first.")
            else:
                lines = []
                for r in rows:
                    emoji = {"LIVE": "🟢", "DRAFT": "⚪", "STOPPED": "🔴", "ERROR": "❌", "SCHEDULED": "⏰"}.get(r.get("status"), "❓")
                    lines.append(f"{emoji} <b>{r.get('name','?')}</b> · {r.get('symbol','?')} {r.get('option_type','?')} {r.get('side','?')} · {r.get('status','?')}")
                await self._send(token, chat_id, "📋 <b>Your Strategies</b>\n\n" + "\n".join(lines) + "\n\nUse /deploy &lt;name&gt; or /exit &lt;name&gt;")
        elif cmd == "/live" or cmd == "/paper":
            if not self.set_mode_fn:
                await self._send(token, chat_id, "❌ Mode switching not available")
                return
            new_mode = "LIVE" if cmd == "/live" else "PAPER"
            try:
                await self.set_mode_fn(user["id"], new_mode)
                warn = "\n⚠️ REAL MONEY orders from now on!" if new_mode == "LIVE" else ""
                await self._send(token, chat_id, f"🔄 Mode switched to <b>{new_mode}</b>{warn}")
            except Exception as e:
                await self._send(token, chat_id, f"❌ {e}")
        elif cmd == "/deploy":
            if not arg:
                await self._send(token, chat_id, "Usage: /deploy &lt;strategy_name&gt;\nList: /strategies")
                return
            if not self.deploy_one_fn:
                await self._send(token, chat_id, "❌ Single-deploy not available")
                return
            target = await self._find_strategy(user["id"], arg)
            if not target:
                await self._send(token, chat_id, f"❌ No strategy matching '{arg}'. Try /strategies")
                return
            try:
                res = await self.deploy_one_fn(user["id"], target["id"])
                await self._send(token, chat_id, f"🚀 <b>Deployed:</b> {target.get('name')}\nStatus: {res.get('status','?')}\nLegs: {len(res.get('orders', []))}")
            except Exception as e:
                await self._send(token, chat_id, f"❌ Deploy failed: {e}")
        elif cmd == "/exit":
            if not arg:
                await self._send(token, chat_id, "Usage: /exit &lt;strategy_name&gt;\nList: /strategies")
                return
            if not self.exit_one_fn:
                await self._send(token, chat_id, "❌ Single-exit not available")
                return
            target = await self._find_strategy(user["id"], arg)
            if not target:
                await self._send(token, chat_id, f"❌ No strategy matching '{arg}'.")
                return
            try:
                res = await self.exit_one_fn(user["id"], target["id"])
                await self._send(token, chat_id, f"🛑 <b>Exited:</b> {target.get('name')}\nCancelled: {len(res.get('cancelled', []))} orders")
            except Exception as e:
                await self._send(token, chat_id, f"❌ Exit failed: {e}")
        elif cmd == "/deployall":
            try:
                res = await self.deploy_all_fn(user["id"])
                msg = "\n".join([f"  {'✅' if r['ok'] else '❌'} {r['name']}" for r in res.get("deployed", [])])
                await self._send(token, chat_id, f"🚀 <b>Deploy All</b>\nTotal: {res['count']}\n{msg or 'No strategies'}")
            except Exception as e:
                await self._send(token, chat_id, f"❌ {e}")
        elif cmd == "/exitall":
            try:
                await self.kill_switch_fn(user["id"], True)
                await self._send(token, chat_id, "🛑 <b>Kill switch ENGAGED</b>\nAll pending orders cancelled.")
            except Exception as e:
                await self._send(token, chat_id, f"❌ {e}")
        elif cmd == "/token":
            try:
                res = await self.auto_token_fn(user["id"])
                await self._send(token, chat_id, f"🔑 <b>Token refreshed</b>\nExpires: {res.get('expiryTime', 'unknown')}")
            except Exception as e:
                await self._send(token, chat_id, f"❌ {e}")
        else:
            await self._send(token, chat_id, "Unknown command. Try /start")

    async def _find_strategy(self, user_id: str, query: str) -> dict | None:
        """Case-insensitive substring match on strategy name; falls back to id-prefix."""
        q = query.strip().lower()
        rows = await self.db.strategies.find({"user_id": user_id}, {"_id": 0}).to_list(100)
        # exact name match first
        for r in rows:
            if (r.get("name") or "").lower() == q:
                return r
        # substring on name
        for r in rows:
            if q in (r.get("name") or "").lower():
                return r
        # id prefix
        for r in rows:
            if (r.get("id") or "").lower().startswith(q):
                return r
        return None

    async def _poll_one_token(self, token: str, chat_users: dict):
        """Poll updates for a single bot token."""
        offset = self._offsets.get(token, 0)
        data = await self._api(token, "getUpdates", {"offset": offset, "timeout": 30}, timeout=35)
        if not data or not data.get("ok"):
            return
        for update in data.get("result", []):
            self._offsets[token] = update["update_id"] + 1
            msg = update.get("message") or update.get("edited_message")
            if not msg:
                continue
            text = msg.get("text", "")
            chat_id = str(msg["chat"]["id"])
            if not text.startswith("/"):
                continue
            user = chat_users.get(chat_id)
            if not user:
                # Unauthorized chat — ignore silently for security
                continue
            try:
                await self._handle_cmd(token, chat_id, text, user)
            except Exception:
                logger.exception("cmd handler failed")

    async def loop(self):
        logger.info("Telegram bot poller started")
        while not self._stopping:
            try:
                # Build map: bot_token → {chat_id → user}
                token_map: dict[str, dict[str, dict]] = {}
                cursor = self.db.broker_config.find(
                    {"telegram_enabled": True, "telegram_bot_token": {"$ne": ""}, "telegram_chat_id": {"$ne": ""}},
                    {"_id": 0, "user_id": 1, "telegram_bot_token": 1, "telegram_chat_id": 1},
                )
                async for cfg in cursor:
                    # decrypt token
                    from services.crypto import decrypt
                    tok = decrypt(cfg.get("telegram_bot_token", ""))
                    cid = cfg.get("telegram_chat_id", "")
                    user = await self.get_chat_user_fn(cfg.get("user_id"))
                    if not tok or not cid or not user:
                        continue
                    token_map.setdefault(tok, {})[cid] = user

                if not token_map:
                    await asyncio.sleep(10)
                    continue
                await asyncio.gather(*[self._poll_one_token(t, cu) for t, cu in token_map.items()])
            except asyncio.CancelledError:
                break
            except Exception:
                logger.exception("tg bot loop error")
                await asyncio.sleep(5)

    def start(self):
        if self._task and not self._task.done():
            return
        self._stopping = False
        self._task = asyncio.create_task(self.loop())

    def stop(self):
        self._stopping = True
        if self._task:
            self._task.cancel()

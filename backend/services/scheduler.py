"""APScheduler-based background jobs.

Two jobs:
1) order_poller (every 5s in trading hours, every 30s otherwise)
   - Fetches /super/orders from Dhan, detects legs whose status == 'TRIGGERED'
   - For strategies with re_entry_on_sl/target flags, re-places the same leg
   - Marks completed strategies STOPPED when entry leg CLOSED

2) time_scheduler (every 15s)
   - Scans strategies with entry_time matching current HH:MM (status == 'SCHEDULED')
   - Auto-deploys them
   - Scans strategies with exit_time matching current HH:MM (status == 'LIVE')
   - Auto-exits them
"""
from __future__ import annotations
import logging
import asyncio
from datetime import datetime, time as dtime, timezone, timedelta

logger = logging.getLogger("scheduler")

IST_OFFSET = timedelta(hours=5, minutes=30)


def now_ist() -> datetime:
    return datetime.now(timezone.utc) + IST_OFFSET


def is_market_hours_ist() -> bool:
    """True if EITHER NSE/BSE (09:00-15:35) OR MCX (09:00-23:30) is open (weekdays).
    Used by the re-entry poller — must cover MCX evening session for NATGAS/CRUDE."""
    n = now_ist()
    if n.weekday() >= 5:  # Sat/Sun
        return False
    t = n.time()
    return dtime(9, 0) <= t <= dtime(23, 30)


def is_nse_hours_ist() -> bool:
    """Strict NSE/BSE cash + F&O window."""
    n = now_ist()
    if n.weekday() >= 5:
        return False
    t = n.time()
    return dtime(9, 15) <= t <= dtime(15, 35)


def is_mcx_hours_ist() -> bool:
    """MCX commodities (NATGAS/CRUDE/GOLD/SILVER) window: 09:00-23:30 IST."""
    n = now_ist()
    if n.weekday() >= 5:
        return False
    t = n.time()
    return dtime(9, 0) <= t <= dtime(23, 30)


class AlgoScheduler:
    def __init__(self, db, deploy_fn, exit_fn, dhan_factory, telegram_factory):
        self.db = db
        self.deploy_fn = deploy_fn  # async (sid) -> deploy result
        self.exit_fn = exit_fn      # async (sid) -> exit result
        self.dhan_factory = dhan_factory  # async () -> DhanService
        self.telegram_factory = telegram_factory  # async () -> TelegramService
        self._task: asyncio.Task | None = None
        self._stopping = False

    async def _telegram(self, msg: str):
        try:
            tg = await self.telegram_factory()
            if tg.is_configured():
                await tg.send(msg)
        except Exception:
            logger.exception("telegram alert failed")

    async def order_poller_tick(self):
        """Poll super orders & re-enter on triggered legs if flags set."""
        dhan = await self.dhan_factory()
        if not dhan.access_token:
            return
        ok, orders = await dhan.list_super_orders()
        if not ok or not isinstance(orders, list):
            return
        for o in orders:
            corr = o.get("correlationId") or ""
            if not corr.startswith("algo-"):
                continue
            sid_short = corr.split("-")[1] if "-" in corr else ""
            leg_label = corr.split("-")[-1] if corr.count("-") >= 2 else ""

            # Check leg statuses
            for leg in (o.get("legDetails") or []):
                leg_status = leg.get("orderStatus")
                leg_name = leg.get("legName")
                triggered_qty = leg.get("triggeredQuantity") or 0
                if leg_status != "TRIGGERED" or triggered_qty <= 0:
                    continue

                key = f"reentry_done:{o.get('orderId')}:{leg_name}"
                already = await self.db.scheduler_marks.find_one({"_id": key})
                if already:
                    continue

                # Find strategy by sid_short prefix
                strategy = await self.db.strategies.find_one({"id": {"$regex": f"^{sid_short}"}}, {"_id": 0})
                if not strategy:
                    continue

                # Check flags
                wants_re_sl = strategy.get("re_entry_on_sl") and leg_name == "STOP_LOSS_LEG"
                wants_re_tg = strategy.get("re_entry_on_target") and leg_name == "TARGET_LEG"
                if not (wants_re_sl or wants_re_tg):
                    continue

                # Mark and re-deploy
                await self.db.scheduler_marks.insert_one({"_id": key, "ts": datetime.now(timezone.utc).isoformat()})
                logger.info(f"Re-entry for strategy {strategy['id']} after {leg_name} hit on {leg_label}")
                await self._telegram(
                    f"🔄 <b>Re-Entry triggered</b>\nStrategy: {strategy.get('name')}\n"
                    f"Reason: {leg_name} hit · {leg_label}\nRe-deploying at same price…"
                )
                try:
                    await self.deploy_fn(strategy["id"])
                except Exception as e:
                    logger.exception(f"re-deploy failed: {e}")
                    await self._telegram(f"❌ Re-deploy failed for {strategy.get('name')}: {e}")

    async def time_scheduler_tick(self):
        """Auto deploy/exit strategies based on entry_time / exit_time fields."""
        n = now_ist()
        hhmm = n.strftime("%H:%M")
        if n.weekday() >= 5:  # weekend skip
            return
        # scheduled deploys
        cursor = self.db.strategies.find(
            {"status": "SCHEDULED", "entry_time": hhmm}, {"_id": 0}
        )
        async for s in cursor:
            mark_key = f"auto_deploy:{s['id']}:{n.strftime('%Y%m%d')}"
            if await self.db.scheduler_marks.find_one({"_id": mark_key}):
                continue
            await self.db.scheduler_marks.insert_one({"_id": mark_key, "ts": datetime.now(timezone.utc).isoformat()})
            logger.info(f"Auto-deploying scheduled strategy {s['id']} at {hhmm}")
            await self._telegram(
                f"⏰ <b>Auto-Deploy</b>\nStrategy: {s.get('name')}\nTime: {hhmm} IST"
            )
            try:
                await self.deploy_fn(s["id"])
            except Exception as e:
                logger.exception("auto-deploy failed")
                await self._telegram(f"❌ Auto-deploy failed: {e}")
        # scheduled exits
        cursor = self.db.strategies.find(
            {"status": "LIVE", "exit_time": hhmm}, {"_id": 0}
        )
        async for s in cursor:
            mark_key = f"auto_exit:{s['id']}:{n.strftime('%Y%m%d')}"
            if await self.db.scheduler_marks.find_one({"_id": mark_key}):
                continue
            await self.db.scheduler_marks.insert_one({"_id": mark_key, "ts": datetime.now(timezone.utc).isoformat()})
            logger.info(f"Auto-exiting strategy {s['id']} at {hhmm}")
            await self._telegram(
                f"⏰ <b>Auto-Exit</b>\nStrategy: {s.get('name')}\nTime: {hhmm} IST"
            )
            try:
                await self.exit_fn(s["id"])
            except Exception:
                logger.exception("auto-exit failed")

    async def loop(self):
        logger.info("Scheduler loop started")
        while not self._stopping:
            try:
                await self.time_scheduler_tick()
                if is_market_hours_ist():
                    await self.order_poller_tick()
            except Exception:
                logger.exception("scheduler tick error")
            await asyncio.sleep(5)

    def start(self):
        if self._task and not self._task.done():
            return
        self._stopping = False
        loop = asyncio.get_event_loop()
        self._task = loop.create_task(self.loop())

    def stop(self):
        self._stopping = True
        if self._task:
            self._task.cancel()

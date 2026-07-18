from fastapi import FastAPI, APIRouter, HTTPException, Query, Request, Depends, Response
from dotenv import load_dotenv
from starlette.middleware.cors import CORSMiddleware
from motor.motor_asyncio import AsyncIOMotorClient
import os
import logging
import asyncio
from pathlib import Path
from pydantic import BaseModel, Field, ConfigDict, EmailStr
from typing import List, Optional, Literal
import uuid
from datetime import datetime, timezone, timedelta
import json

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / ".env")

from services.dhan_service import DhanService
from services.scrip_master import ScripMaster
from services.strike_selector import StrikeSelector, SYMBOL_META
from services.telegram_service import TelegramService
from services.scheduler import AlgoScheduler
from services.telegram_bot import TelegramBot
from services.crypto import encrypt, decrypt
from services.auth import (
    hash_password,
    verify_password,
    create_access_token,
    current_user as _current_user_dep,
    is_subscribed,
    require_subscription,
)
from services.razorpay_service import RazorpayService
import pyotp
import httpx

mongo_url = os.environ["MONGO_URL"]
client = AsyncIOMotorClient(mongo_url)
db = client[os.environ["DB_NAME"]]

app = FastAPI(title=os.environ.get("APP_NAME", "Rachi Algo Console"))
api_router = APIRouter(prefix="/api")

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger("algo")
scrip = ScripMaster()


# ---------- Models ----------
class User(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    email: str
    name: str = ""
    phone: str = ""
    role: Literal["user", "admin"] = "user"
    trial_ends_at: str = ""
    subscription_active: bool = False
    subscription_end_at: str = ""
    razorpay_subscription_id: str = ""
    razorpay_customer_id: str = ""
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class SignupReq(BaseModel):
    email: EmailStr
    password: str
    name: str = ""
    phone: str = ""


class LoginReq(BaseModel):
    email: EmailStr
    password: str


class BrokerConfig(BaseModel):
    model_config = ConfigDict(extra="ignore")
    user_id: str = ""
    broker: str = "dhan"
    dhan_client_id: str = ""
    access_token: str = ""
    totp_secret: str = ""
    broker_pin: str = ""
    consumer_key: str = ""
    consumer_secret: str = ""
    mode: Literal["LIVE", "PAPER"] = "PAPER"
    auto_square_off: str = "15:15"
    max_loss: float = -5000.0
    max_profit: float = 10000.0
    kill_switch: bool = False
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    telegram_enabled: bool = False
    updated_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class StrategyConfig(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    user_id: str = ""
    name: str = "Untitled"
    exchange: Literal["NSE", "BSE", "MCX"] = "NSE"
    exchange_segment: str = "NSE_FNO"
    symbol: str = "NIFTY"
    custom_symbol: str = ""
    instrument_family: Literal["Option", "Future", "Equity"] = "Option"
    side: Literal["BUY", "SELL"] = "BUY"
    option_type: Literal["CE", "PE"] = "CE"
    moneyness: str = "ATM"
    strike_selection: Literal["AUTO", "MANUAL"] = "AUTO"
    manual_strike: float = 0
    expiry_type: Literal["CURRENT", "NEXT"] = "CURRENT"
    lot_size: int = 0
    quantity: int = 1
    entry_type: Literal["MARKET", "LIMIT", "Premium"] = "LIMIT"
    entry_price: float = 0
    limit_price: float = 0
    sl_points: float = 2.0
    target_gap: float = 10.0
    t1: float = 0
    t2: float = 0
    t3: float = 0
    t1_qty_pct: float = 25
    t2_qty_pct: float = 25
    t3_qty_pct: float = 50
    trailing_sl: float = 0
    strategy_mtm_sl: float = 0
    strategy_mtm_target: float = 0
    re_entry_on_sl: bool = True
    re_entry_on_target: bool = False
    max_reentries: int = 5  # after this many SL/Target re-entries, strategy auto-stops (0 = disabled, -1 = unlimited)
    reentry_count: int = 0  # runtime counter; reset via /strategy/{id}/reset-reentry
    reentry_grace_seconds: int = 0  # wait N seconds after SL/Target hit before re-entering (whipsaw guard)
    entry_filter: Literal["NONE", "UPTICK_ONLY", "DOWNTICK_ONLY"] = "NONE"
    qty_split_mode: Literal["PERCENT", "EQUAL"] = "PERCENT"
    entry_time: str = ""
    exit_time: str = ""
    product_type: Literal["INTRADAY", "CNC", "MARGIN", "MTF"] = "INTRADAY"
    status: str = "DRAFT"
    notes: str = ""
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    updated_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class TradeLog(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    user_id: str = ""
    strategy_id: Optional[str] = None
    kind: str
    message: str
    payload: dict = {}
    ts: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


# ---------- Helpers ----------
async def current_user(request: Request) -> dict:
    return await _current_user_dep(request, db)


async def admin_only(user: dict = Depends(current_user)):
    if user.get("role") != "admin":
        raise HTTPException(403, "Admin only")
    return user


async def gated_user(user: dict = Depends(current_user)):
    await require_subscription(user)
    return user


async def get_broker(user_id: str) -> BrokerConfig:
    doc = await db.broker_config.find_one({"user_id": user_id, "broker": "dhan"}, {"_id": 0})
    if not doc:
        return BrokerConfig(user_id=user_id)
    for f in ("access_token", "broker_pin", "totp_secret", "telegram_bot_token"):
        if doc.get(f):
            doc[f] = decrypt(doc[f])
    return BrokerConfig(**doc)


def _encrypt_for_storage(payload: dict) -> dict:
    out = dict(payload)
    for f in ("access_token", "broker_pin", "totp_secret", "telegram_bot_token"):
        if out.get(f):
            out[f] = encrypt(out[f])
    return out


async def log_event(user_id: str, kind: str, message: str, strategy_id: Optional[str] = None, payload: Optional[dict] = None):
    entry = TradeLog(user_id=user_id, kind=kind, message=message, strategy_id=strategy_id, payload=payload or {})
    await db.trade_logs.insert_one(entry.model_dump())
    logger.info(f"[{user_id[:8]}][{kind}] {message}")


def get_dhan(cfg: BrokerConfig) -> DhanService:
    return DhanService(client_id=cfg.dhan_client_id, access_token=cfg.access_token)


# ---------- Auth Endpoints ----------
@api_router.post("/auth/register")
async def auth_register(req: SignupReq, response: Response):
    email = req.email.lower().strip()
    if await db.users.find_one({"email": email}):
        raise HTTPException(400, "Email already registered")
    trial_days = int(os.environ.get("TRIAL_DAYS", "7"))
    user = User(
        email=email,
        name=req.name,
        phone=req.phone,
        trial_ends_at=(datetime.now(timezone.utc) + timedelta(days=trial_days)).isoformat(),
    )
    doc = user.model_dump()
    doc["password_hash"] = hash_password(req.password)
    await db.users.insert_one(doc)
    token = create_access_token(user.id, user.email, user.role)
    response.set_cookie("access_token", token, httponly=True, samesite="lax", max_age=7 * 86400, path="/")
    return {"user": user.model_dump(), "access_token": token, "subscribed": is_subscribed(doc)}


@api_router.post("/auth/login")
async def auth_login(req: LoginReq, response: Response):
    email = req.email.lower().strip()
    user = await db.users.find_one({"email": email})
    if not user or not verify_password(req.password, user.get("password_hash", "")):
        raise HTTPException(401, "Invalid email or password")
    user_obj = {k: v for k, v in user.items() if k not in ("_id", "password_hash")}
    token = create_access_token(user["id"], user["email"], user.get("role", "user"))
    response.set_cookie("access_token", token, httponly=True, samesite="lax", max_age=7 * 86400, path="/")
    return {"user": user_obj, "access_token": token, "subscribed": is_subscribed(user)}


@api_router.post("/auth/logout")
async def auth_logout(response: Response):
    response.delete_cookie("access_token", path="/")
    return {"ok": True}


@api_router.get("/auth/me")
async def auth_me(user: dict = Depends(current_user)):
    return {"user": user, "subscribed": is_subscribed(user)}


# ---------- Billing ----------
razorpay = RazorpayService()


@api_router.get("/billing/status")
async def billing_status(user: dict = Depends(current_user)):
    trial_end = user.get("trial_ends_at", "")
    in_trial = False
    if trial_end:
        try:
            in_trial = datetime.fromisoformat(trial_end.replace("Z", "+00:00")) > datetime.now(timezone.utc)
        except Exception:
            pass
    return {
        "subscribed": is_subscribed(user),
        "in_trial": in_trial,
        "trial_ends_at": trial_end,
        "subscription_active": user.get("subscription_active", False),
        "subscription_end_at": user.get("subscription_end_at", ""),
        "razorpay_subscription_id": user.get("razorpay_subscription_id", ""),
        "price_inr": int(os.environ.get("SUBSCRIPTION_PRICE_INR", "1000")),
        "razorpay_key_id": os.environ.get("RAZORPAY_KEY_ID", ""),
        "razorpay_configured": razorpay.is_configured(),
    }


@api_router.post("/billing/subscribe")
async def billing_subscribe(user: dict = Depends(current_user)):
    if not razorpay.is_configured():
        raise HTTPException(503, "Payment gateway not configured. Contact support.")
    price = int(os.environ.get("SUBSCRIPTION_PRICE_INR", "1000"))
    ok, plan_id = await razorpay.create_or_get_plan(price)
    if not ok:
        raise HTTPException(500, f"Plan creation failed: {plan_id}")
    ok, sub = await razorpay.create_subscription(plan_id, total_count=12, trial_days=int(os.environ.get("TRIAL_DAYS", "7")), notes={"user_id": user["id"], "email": user["email"]})
    if not ok:
        raise HTTPException(500, f"Subscription creation failed: {sub}")
    await db.users.update_one({"id": user["id"]}, {"$set": {"razorpay_subscription_id": sub["id"]}})
    return {"subscription_id": sub["id"], "short_url": sub.get("short_url"), "status": sub.get("status")}


@api_router.post("/billing/webhook")
async def billing_webhook(request: Request):
    body = await request.body()
    sig = request.headers.get("x-razorpay-signature", "")
    if not razorpay.verify_webhook(body, sig):
        raise HTTPException(400, "Invalid signature")
    try:
        data = json.loads(body)
    except Exception:
        raise HTTPException(400, "Invalid JSON")
    event = data.get("event", "")
    sub_entity = data.get("payload", {}).get("subscription", {}).get("entity", {})
    sub_id = sub_entity.get("id")
    if not sub_id:
        return {"ok": True, "ignored": event}
    user = await db.users.find_one({"razorpay_subscription_id": sub_id})
    if not user:
        return {"ok": True, "no_user": sub_id}
    if event in ("subscription.activated", "subscription.charged", "subscription.resumed"):
        end_ts = sub_entity.get("current_end") or sub_entity.get("end_at")
        end_iso = datetime.fromtimestamp(end_ts, tz=timezone.utc).isoformat() if end_ts else ""
        await db.users.update_one({"id": user["id"]}, {"$set": {"subscription_active": True, "subscription_end_at": end_iso}})
    elif event in ("subscription.cancelled", "subscription.completed", "subscription.halted", "subscription.paused"):
        await db.users.update_one({"id": user["id"]}, {"$set": {"subscription_active": False}})
    await log_event(user["id"], "INFO", f"Razorpay webhook: {event}", payload=sub_entity)
    return {"ok": True, "event": event}


# ---------- Admin ----------
@api_router.get("/admin/stats")
async def admin_stats(_: dict = Depends(admin_only)):
    total = await db.users.count_documents({})
    active = await db.users.count_documents({"subscription_active": True})
    in_trial = await db.users.count_documents({"trial_ends_at": {"$gt": datetime.now(timezone.utc).isoformat()}, "subscription_active": False})
    mrr = active * int(os.environ.get("SUBSCRIPTION_PRICE_INR", "1000"))
    rows = await db.users.find({}, {"_id": 0, "password_hash": 0}).sort("created_at", -1).to_list(200)
    return {"total_users": total, "active_subscribers": active, "in_trial": in_trial, "mrr_inr": mrr, "users": rows}


# ---------- Broker Endpoints (per-tenant) ----------
@api_router.get("/broker/config", response_model=BrokerConfig)
async def broker_config_get(user: dict = Depends(current_user)):
    return await get_broker(user["id"])


@api_router.post("/broker/config", response_model=BrokerConfig)
async def broker_config_save(cfg: BrokerConfig, user: dict = Depends(gated_user)):
    cfg.user_id = user["id"]
    cfg.updated_at = datetime.now(timezone.utc).isoformat()
    await db.broker_config.update_one(
        {"user_id": user["id"], "broker": "dhan"},
        {"$set": _encrypt_for_storage(cfg.model_dump())},
        upsert=True,
    )
    await log_event(user["id"], "INFO", "Broker credentials updated")
    return cfg


@api_router.get("/broker/runtime-ip")
async def runtime_ip():
    try:
        async with httpx.AsyncClient(timeout=5) as c:
            r = await c.get("https://api.ipify.org?format=json")
        ip = r.json().get("ip") if r.status_code == 200 else "unknown"
    except Exception:
        ip = "unknown"
    primary = (os.environ.get("STATIC_IP", "") or "").strip().strip('"').strip("'")
    secondary = (os.environ.get("SECONDARY_STATIC_IP", "") or "").strip().strip('"').strip("'")
    ip_clean = (ip or "").strip()
    matches = bool(ip_clean and ip_clean != "unknown" and (ip_clean == primary or ip_clean == secondary))
    return {"runtime_ip": ip_clean, "whitelisted_primary": primary, "whitelisted_secondary": secondary, "matches": matches}


@api_router.post("/broker/validate")
async def broker_validate(user: dict = Depends(current_user)):
    cfg = await get_broker(user["id"])
    if not cfg.dhan_client_id or not cfg.access_token:
        return {"valid": False, "message": "Client ID / Access Token missing"}
    dhan = get_dhan(cfg)
    ok, data = await dhan.get_profile()
    await log_event(user["id"], "INFO" if ok else "ERROR", f"Token validation: {'OK' if ok else 'FAILED'}", payload=data)
    return {"valid": ok, "profile": data if ok else None, "error": None if ok else data}


@api_router.post("/broker/auto-token")
async def broker_auto_token(user: dict = Depends(gated_user)):
    cfg = await get_broker(user["id"])
    if not cfg.dhan_client_id or not cfg.broker_pin or not cfg.totp_secret:
        raise HTTPException(400, "Client ID, PIN and TOTP Secret all required for auto-token.")
    try:
        totp_code = pyotp.TOTP(cfg.totp_secret.replace(" ", "")).now()
    except Exception as e:
        raise HTTPException(400, f"Invalid TOTP secret: {e}")
    url = "https://auth.dhan.co/app/generateAccessToken"
    params = {"dhanClientId": cfg.dhan_client_id, "pin": cfg.broker_pin, "totp": totp_code}
    try:
        async with httpx.AsyncClient(timeout=20) as c:
            r = await c.post(url, params=params)
        if r.status_code >= 400:
            err = r.json() if r.headers.get("content-type", "").startswith("application/json") else {"text": r.text}
            await log_event(user["id"], "ERROR", f"Auto-token failed: {r.status_code}", payload=err)
            raise HTTPException(400, f"Dhan rejected auto-token: {err}")
        data = r.json()
        new_token = data.get("accessToken")
        if not new_token:
            raise HTTPException(500, "Dhan response missing accessToken")
        await db.broker_config.update_one(
            {"user_id": user["id"], "broker": "dhan"},
            {"$set": {"access_token": encrypt(new_token), "updated_at": datetime.now(timezone.utc).isoformat()}},
            upsert=True,
        )
        await log_event(user["id"], "INFO", f"Auto-token refreshed via TOTP — expiry {data.get('expiryTime')}")
        return {"ok": True, "expiryTime": data.get("expiryTime"), "dhanClientName": data.get("dhanClientName")}
    except HTTPException:
        raise
    except Exception as e:
        await log_event(user["id"], "ERROR", f"Auto-token exception: {e}")
        raise HTTPException(500, str(e))


@api_router.post("/telegram/test")
async def telegram_test(user: dict = Depends(current_user)):
    cfg = await get_broker(user["id"])
    tg = TelegramService(cfg.telegram_bot_token, cfg.telegram_chat_id)
    if not tg.is_configured():
        raise HTTPException(400, "Telegram bot token + chat id not set")
    ok, data = await tg.test()
    await log_event(user["id"], "INFO" if ok else "ERROR", f"Telegram test: {'OK' if ok else 'FAILED'}", payload=data)
    return {"ok": ok, "data": data}


@api_router.get("/broker/profile")
async def broker_profile(user: dict = Depends(current_user)):
    cfg = await get_broker(user["id"])
    dhan = get_dhan(cfg)
    ok, data = await dhan.get_profile()
    return {"ok": ok, "data": data}


@api_router.post("/broker/kill-switch")
async def kill_switch(enable: bool = True, user: dict = Depends(gated_user)):
    cfg = await get_broker(user["id"])
    await db.broker_config.update_one({"user_id": user["id"], "broker": "dhan"}, {"$set": {"kill_switch": enable}}, upsert=True)
    if enable:
        dhan = get_dhan(cfg)
        ok, orders = await dhan.list_super_orders()
        cancelled = 0
        if ok and isinstance(orders, list):
            for o in orders:
                if o.get("orderStatus") in ("PENDING", "TRANSIT", "PART_TRADED"):
                    await dhan.cancel_super_order(o["orderId"], "ENTRY_LEG")
                    cancelled += 1
        await log_event(user["id"], "ERROR", f"KILL SWITCH engaged — cancelled {cancelled} orders")
    else:
        await log_event(user["id"], "INFO", "Kill switch disengaged")
    return {"kill_switch": enable}


# ---------- Scrip ----------
@api_router.get("/scrip/symbols")
async def scrip_symbols():
    return {"symbols": SYMBOL_META}


@api_router.get("/scrip/resolve")
async def scrip_resolve(
    symbol: str = Query(...),
    instrument_family: str = Query("Option"),
    option_type: str = Query("CE"),
    moneyness: str = Query("ATM"),
    expiry_type: str = Query("CURRENT"),
    manual_strike: float = Query(0),
    strike_selection: str = Query("AUTO"),
    user: dict = Depends(current_user),
):
    cfg = await get_broker(user["id"])
    dhan = get_dhan(cfg)
    meta = SYMBOL_META.get(symbol.upper())
    if not meta:
        raise HTTPException(404, f"Symbol {symbol} not supported")
    await scrip.ensure_loaded()
    spot_ltp = None
    if cfg.access_token and cfg.dhan_client_id:
        # 1) Try the configured spot index (NIFTY, BANKNIFTY, SENSEX, etc.)
        if meta.get("spot_security_id"):
            spot_ltp = await dhan.get_spot_ltp(meta["spot_segment"], meta["spot_security_id"])
        # 2) MCX fallback — no spot index exists for commodities, use nearest
        #    future contract's LTP as the reference price.
        if not spot_ltp and meta.get("fno_segment") == "MCX_COMM":
            fut = scrip.find_nearest_future(symbol.upper())
            if fut and fut.get("security_id"):
                spot_ltp = await dhan.get_spot_ltp(fut["exchange_segment"], str(fut["security_id"]))
    if strike_selection == "MANUAL" and manual_strike:
        strike = float(manual_strike)
    elif spot_ltp:
        strike = StrikeSelector.pick_strike(spot=spot_ltp, step=meta["strike_step"], moneyness=moneyness, option_type=option_type)
    else:
        strike = 0
    # Some MCX symbols (e.g. NATGASMINI futures) list their options under a
    # DIFFERENT underlying name (NATURALGASM). Use `option_underlying` override
    # from SYMBOL_META, falling back to the symbol itself.
    opt_underlying = (meta.get("option_underlying") or symbol).upper()
    contract = scrip.find_option(underlying=opt_underlying, segment=meta["fno_segment"], strike=strike, option_type=option_type, expiry_type=expiry_type) if strike else None

    # MCX safety net: if LTP failed AND no manual strike, pick the middle strike
    # from the available option chain so the user at least has a valid contract.
    available_strikes: list = []
    if not contract:
        available_strikes = scrip.list_option_strikes(
            underlying=opt_underlying, option_type=option_type, expiry_type=expiry_type
        )
        if available_strikes and strike_selection != "MANUAL":
            # Pick the middle strike (best guess for ATM without live LTP)
            mid = available_strikes[len(available_strikes) // 2]
            strike = mid["strike"]
            contract = {
                "security_id": mid["security_id"],
                "expiry": mid["expiry"],
                "lot_size": mid["lot_size"],
                "trading_symbol": mid["trading_symbol"],
            }

    return {
        "symbol": symbol, "spot_ltp": spot_ltp, "strike": strike,
        "lot_size": contract.get("lot_size") if contract else meta.get("lot_size", 0),
        "expiry": contract.get("expiry") if contract else None,
        "security_id": contract.get("security_id") if contract else None,
        "trading_symbol": contract.get("trading_symbol") if contract else None,
        "exchange_segment": meta["fno_segment"],
        "available_strikes": [{"strike": s["strike"], "security_id": s["security_id"], "trading_symbol": s["trading_symbol"]} for s in available_strikes[:60]],
    }


# ---------- Strategy ----------
@api_router.get("/strategy", response_model=List[StrategyConfig])
async def list_strategies(user: dict = Depends(current_user)):
    rows = await db.strategies.find({"user_id": user["id"]}, {"_id": 0}).to_list(200)
    return [StrategyConfig(**r) for r in rows]


@api_router.post("/strategy", response_model=StrategyConfig)
async def save_strategy(s: StrategyConfig, user: dict = Depends(gated_user)):
    s.user_id = user["id"]
    s.updated_at = datetime.now(timezone.utc).isoformat()
    await db.strategies.update_one({"id": s.id, "user_id": user["id"]}, {"$set": s.model_dump()}, upsert=True)
    return s


@api_router.delete("/strategy/{sid}")
async def delete_strategy(sid: str, user: dict = Depends(current_user)):
    await db.strategies.delete_one({"id": sid, "user_id": user["id"]})
    return {"ok": True}


@api_router.post("/strategy/{sid}/reset-reentry")
async def reset_reentry(sid: str, user: dict = Depends(current_user)):
    """Reset the reentry counter for a strategy back to 0.
    Useful when the max_reentries cap was hit and user wants to resume."""
    r = await db.strategies.update_one(
        {"id": sid, "user_id": user["id"]},
        {"$set": {"reentry_count": 0, "updated_at": datetime.now(timezone.utc).isoformat()}},
    )
    if r.matched_count == 0:
        raise HTTPException(404, "Strategy not found")
    await log_event(user["id"], "INFO", "Re-entry counter reset to 0", strategy_id=sid)
    return {"ok": True, "reentry_count": 0}


async def _deploy_strategy_internal(sid: str, user_id: str):
    doc = await db.strategies.find_one({"id": sid, "user_id": user_id}, {"_id": 0})
    if not doc:
        raise HTTPException(404, "Strategy not found")
    s = StrategyConfig(**doc)
    cfg = await get_broker(user_id)
    if cfg.kill_switch:
        raise HTTPException(400, "Kill switch is engaged")
    meta = SYMBOL_META.get(s.symbol.upper())
    if not meta:
        raise HTTPException(400, f"Unsupported symbol {s.symbol}")
    resolution = await scrip_resolve(
        symbol=s.symbol, instrument_family=s.instrument_family, option_type=s.option_type,
        moneyness=s.moneyness, expiry_type=s.expiry_type, manual_strike=s.manual_strike,
        strike_selection=s.strike_selection, user={"id": user_id},
    )
    security_id = resolution["security_id"]
    if not security_id:
        raise HTTPException(400, "Could not resolve security_id")
    total_qty = max(1, int(s.quantity))
    # Quantity split: PERCENT (custom %) or EQUAL (33/33/34). Legs with 0 qty
    # are SKIPPED — this supports single-target strategies (t1_qty_pct=100, t2=0, t3=0).
    if s.qty_split_mode == "EQUAL":
        q1 = total_qty // 3
        q2 = total_qty // 3
        q3 = total_qty - q1 - q2
    else:
        # If user set a pct to 0 explicitly, honour it (no forced min 1).
        q1 = int(round(total_qty * s.t1_qty_pct / 100)) if s.t1_qty_pct > 0 else 0
        q2 = int(round(total_qty * s.t2_qty_pct / 100)) if s.t2_qty_pct > 0 else 0
        q3 = int(round(total_qty * s.t3_qty_pct / 100)) if s.t3_qty_pct > 0 else 0
        # Ensure sum matches total_qty; adjust largest non-zero leg
        diff = total_qty - (q1 + q2 + q3)
        if diff != 0:
            # Add diff to whichever leg has the largest allocation (or T1 if all equal)
            largest = max(("q3", q3), ("q2", q2), ("q1", q1), key=lambda x: x[1])[0]
            if largest == "q1":
                q1 += diff
            elif largest == "q2":
                q2 += diff
            else:
                q3 += diff
        # Absolute minimum: at least 1 leg must have qty >= 1
        if q1 + q2 + q3 <= 0:
            q1 = total_qty

    # Momentum filter — block trade if direction not confirmed
    dhan = get_dhan(cfg)
    if s.entry_filter in ("UPTICK_ONLY", "DOWNTICK_ONLY") and cfg.access_token:
        try:
            ltp1 = await dhan.get_spot_ltp(meta["fno_segment"], security_id)
            await asyncio.sleep(2)
            ltp2 = await dhan.get_spot_ltp(meta["fno_segment"], security_id)
            if ltp1 and ltp2:
                rising = ltp2 > ltp1
                if s.entry_filter == "UPTICK_ONLY" and not rising:
                    msg = f"Momentum filter blocked: {s.symbol} {s.option_type} price falling ({ltp1}→{ltp2})"
                    await log_event(user_id, "INFO", msg, strategy_id=sid)
                    return {"status": "FILTERED", "reason": msg, "orders": []}
                if s.entry_filter == "DOWNTICK_ONLY" and rising:
                    msg = f"Momentum filter blocked: {s.symbol} {s.option_type} price rising ({ltp1}→{ltp2})"
                    await log_event(user_id, "INFO", msg, strategy_id=sid)
                    return {"status": "FILTERED", "reason": msg, "orders": []}
        except Exception:
            pass  # if filter check fails, proceed (don't block)

    splits = [("T1", q1, s.t1 or (s.entry_price + s.target_gap)),
              ("T2", q2, s.t2 or (s.entry_price + 2 * s.target_gap)),
              ("T3", q3, s.t3 or (s.entry_price + 3 * s.target_gap))]
    orders_placed = []
    for label, qty, tgt in splits:
        if qty <= 0:
            continue
        sl_price = round(s.entry_price - s.sl_points, 2) if s.side == "BUY" else round(s.entry_price + s.sl_points, 2)
        body = {
            "dhanClientId": cfg.dhan_client_id, "correlationId": f"algo-{sid[:8]}-{label}",
            "transactionType": s.side, "exchangeSegment": meta["fno_segment"], "productType": s.product_type,
            "orderType": "LIMIT" if s.entry_type != "MARKET" else "MARKET", "securityId": str(security_id),
            "quantity": qty * (resolution["lot_size"] or meta.get("lot_size", 1)), "price": s.entry_price,
            "targetPrice": tgt, "stopLossPrice": sl_price, "trailingJump": s.trailing_sl or 0,
        }
        if cfg.mode == "PAPER":
            placed = {"orderId": f"PAPER-{uuid.uuid4().hex[:10]}", "orderStatus": "PENDING", "paper": True}
            ok = True
        else:
            ok, placed = await dhan.place_super_order(body)
        orders_placed.append({"leg": label, "qty": qty, "body": body, "result": placed, "ok": ok})
        await log_event(user_id, "ORDER" if ok else "ERROR",
                        f"{cfg.mode} {label} {s.side} {s.symbol} {resolution['strike']}{s.option_type} qty={qty} tgt={tgt} sl={sl_price}",
                        strategy_id=sid, payload={"req": body, "res": placed})
    new_status = "LIVE" if all(o["ok"] for o in orders_placed) else "ERROR"
    await db.strategies.update_one({"id": sid, "user_id": user_id}, {"$set": {"status": new_status, "updated_at": datetime.now(timezone.utc).isoformat()}})
    tg = TelegramService(cfg.telegram_bot_token, cfg.telegram_chat_id)
    if cfg.telegram_enabled and tg.is_configured():
        legs_txt = "\n".join([f"  • {o['leg']} qty={o['qty']} → {o['result'].get('orderId','?')}" for o in orders_placed])
        await tg.send(
            f"{'🚀' if new_status == 'LIVE' else '⚠️'} <b>{cfg.mode} Deploy {new_status}</b>\n"
            f"<b>{s.name}</b>\n{s.symbol} {resolution['strike']}{s.option_type} · {s.side} · qty={total_qty} lot\n"
            f"Entry ₹{s.entry_price} · SL ₹{round(s.entry_price - s.sl_points, 2)}\n{legs_txt}"
        )
    return {"status": new_status, "orders": orders_placed, "resolution": resolution}


@api_router.post("/strategy/{sid}/deploy")
async def deploy_strategy(sid: str, user: dict = Depends(gated_user)):
    return await _deploy_strategy_internal(sid, user["id"])


@api_router.post("/strategy/{sid}/exit")
async def exit_strategy(sid: str, user: dict = Depends(current_user)):
    cfg = await get_broker(user["id"])
    dhan = get_dhan(cfg)
    ok, orders = await dhan.list_super_orders()
    cancelled = []
    if ok and isinstance(orders, list):
        for o in orders:
            if (o.get("correlationId") or "").startswith(f"algo-{sid[:8]}") and o.get("orderStatus") in ("PENDING", "TRANSIT", "PART_TRADED"):
                await dhan.cancel_super_order(o["orderId"], "ENTRY_LEG")
                cancelled.append(o["orderId"])
    await db.strategies.update_one({"id": sid, "user_id": user["id"]}, {"$set": {"status": "STOPPED"}})
    await log_event(user["id"], "INFO", f"Strategy {sid} exit — cancelled {len(cancelled)} orders", strategy_id=sid)
    return {"ok": True, "cancelled": cancelled}


@api_router.post("/strategy/deploy-all")
async def deploy_all(user: dict = Depends(gated_user)):
    """Deploy all DRAFT strategies of the user (parallel multi-index trading)."""
    rows = await db.strategies.find({"user_id": user["id"], "status": {"$in": ["DRAFT", "STOPPED", "ERROR"]}}, {"_id": 0}).to_list(50)
    results = []
    for r in rows:
        try:
            res = await _deploy_strategy_internal(r["id"], user["id"])
            results.append({"id": r["id"], "name": r["name"], "ok": True, "status": res["status"]})
        except Exception as e:
            results.append({"id": r["id"], "name": r["name"], "ok": False, "error": str(e)})
    return {"deployed": results, "count": len(results)}


# ---------- Orders / Positions / Logs / Funds ----------
@api_router.get("/orders")
async def get_orders(user: dict = Depends(current_user)):
    cfg = await get_broker(user["id"])
    dhan = get_dhan(cfg)
    ok, data = await dhan.list_super_orders()
    return {"ok": ok, "orders": data if ok else []}


@api_router.get("/positions")
async def get_positions(user: dict = Depends(current_user)):
    cfg = await get_broker(user["id"])
    dhan = get_dhan(cfg)
    ok, data = await dhan.get_positions()
    return {"ok": ok, "positions": data if ok else []}


@api_router.get("/funds")
async def get_funds(user: dict = Depends(current_user)):
    cfg = await get_broker(user["id"])
    dhan = get_dhan(cfg)
    ok, data = await dhan.get_funds()
    return {"ok": ok, "funds": data if ok else {}}


@api_router.get("/logs", response_model=List[TradeLog])
async def get_logs(limit: int = 200, user: dict = Depends(current_user)):
    rows = await db.trade_logs.find({"user_id": user["id"]}, {"_id": 0}).sort("ts", -1).to_list(limit)
    return [TradeLog(**r) for r in rows]


@api_router.delete("/logs")
async def clear_logs(user: dict = Depends(current_user)):
    await db.trade_logs.delete_many({"user_id": user["id"]})
    return {"ok": True}


# ---------- Public ----------
@api_router.get("/")
async def root():
    return {"service": os.environ.get("APP_NAME", "Rachi Algo Console"), "status": "ok"}


@api_router.get("/config/public")
async def public_config():
    return {
        "app_name": os.environ.get("APP_NAME", "Rachi Algo Console"),
        "default_exchange": os.environ.get("DEFAULT_EXCHANGE", "NSE"),
        "default_symbol": os.environ.get("DEFAULT_SYMBOL", "BANKNIFTY"),
        "default_lot_size": int(os.environ.get("DEFAULT_LOT_SIZE", "0") or 0),
        "auto_square_off": os.environ.get("AUTO_SQUARE_OFF_TIME", "15:15"),
        "max_orders_per_second": int(os.environ.get("MAX_ORDERS_PER_SECOND", "10") or 10),
        "static_ip": os.environ.get("STATIC_IP", ""),
        "secondary_static_ip": os.environ.get("SECONDARY_STATIC_IP", ""),
        "subscription_price_inr": int(os.environ.get("SUBSCRIPTION_PRICE_INR", "1000")),
        "trial_days": int(os.environ.get("TRIAL_DAYS", "7")),
        "razorpay_configured": bool(os.environ.get("RAZORPAY_KEY_ID")),
    }


@api_router.get("/health")
async def health():
    return {"status": "ok", "scrip_loaded": scrip.is_loaded(), "scheduler_running": scheduler is not None and scheduler._task is not None and not scheduler._task.done()}


# ---------- Scheduler factories (no user context — use first user with config or skip) ----------
async def _all_active_users():
    cursor = db.users.find({}, {"_id": 0, "id": 1})
    async for u in cursor:
        yield u["id"]


async def _dhan_factory_for(user_id: str):
    cfg = await get_broker(user_id)
    return get_dhan(cfg)


async def _telegram_factory_for(user_id: str):
    cfg = await get_broker(user_id)
    return TelegramService(cfg.telegram_bot_token, cfg.telegram_chat_id) if cfg.telegram_enabled else TelegramService("", "")


# Scheduler now needs to iterate per-user. Adapt by giving it factories that take user_id.
# To keep services/scheduler.py simple, we wrap loop ourselves.
class MultiTenantScheduler:
    def __init__(self):
        self._task = None
        self._stopping = False

    def start(self):
        if self._task and not self._task.done():
            return
        self._stopping = False
        self._task = asyncio.create_task(self._loop())

    def stop(self):
        self._stopping = True
        if self._task:
            self._task.cancel()

    async def _loop(self):
        from services.scheduler import is_market_hours_ist, now_ist
        logger.info("Multi-tenant scheduler loop started")
        while not self._stopping:
            try:
                # Time scheduler tick — per user
                n = now_ist()
                hhmm = n.strftime("%H:%M")
                if n.weekday() < 5:
                    # auto-deploy SCHEDULED strategies
                    cur = db.strategies.find({"status": "SCHEDULED", "entry_time": hhmm}, {"_id": 0})
                    async for s in cur:
                        mark = f"auto_deploy:{s['id']}:{n.strftime('%Y%m%d')}"
                        if await db.scheduler_marks.find_one({"_id": mark}):
                            continue
                        await db.scheduler_marks.insert_one({"_id": mark, "ts": datetime.now(timezone.utc).isoformat()})
                        try:
                            await _deploy_strategy_internal(s["id"], s.get("user_id", ""))
                        except Exception:
                            logger.exception("auto-deploy failed")
                    # auto-exit LIVE strategies
                    cur = db.strategies.find({"status": "LIVE", "exit_time": hhmm}, {"_id": 0})
                    async for s in cur:
                        mark = f"auto_exit:{s['id']}:{n.strftime('%Y%m%d')}"
                        if await db.scheduler_marks.find_one({"_id": mark}):
                            continue
                        await db.scheduler_marks.insert_one({"_id": mark, "ts": datetime.now(timezone.utc).isoformat()})
                        try:
                            cfg = await get_broker(s.get("user_id", ""))
                            dhan = get_dhan(cfg)
                            ok, orders = await dhan.list_super_orders()
                            if ok and isinstance(orders, list):
                                for o in orders:
                                    if (o.get("correlationId") or "").startswith(f"algo-{s['id'][:8]}") and o.get("orderStatus") in ("PENDING", "TRANSIT", "PART_TRADED"):
                                        await dhan.cancel_super_order(o["orderId"], "ENTRY_LEG")
                            await db.strategies.update_one({"id": s["id"]}, {"$set": {"status": "STOPPED"}})
                        except Exception:
                            logger.exception("auto-exit failed")

                # Daily MTM summary @ 15:30 IST
                if n.weekday() < 5 and hhmm == "15:30":
                    mark = f"daily_mtm:{n.strftime('%Y%m%d')}"
                    if not await db.scheduler_marks.find_one({"_id": mark}):
                        await db.scheduler_marks.insert_one({"_id": mark, "ts": datetime.now(timezone.utc).isoformat()})
                        async for uid in _all_active_users():
                            try:
                                cfg = await get_broker(uid)
                                if not cfg.telegram_enabled:
                                    continue
                                dhan = get_dhan(cfg)
                                ok_p, positions = await dhan.get_positions()
                                ok_f, funds = await dhan.get_funds()
                                pnl = 0
                                if ok_p and isinstance(positions, list):
                                    pnl = sum((p.get("realizedProfit", 0) or 0) + (p.get("unrealizedProfit", 0) or 0) for p in positions)
                                tg = TelegramService(cfg.telegram_bot_token, cfg.telegram_chat_id)
                                await tg.send(
                                    f"📊 <b>Daily MTM Summary</b>\n"
                                    f"Date: {n.strftime('%d %b %Y')}\n"
                                    f"P&L: ₹{pnl:.2f}\n"
                                    f"Positions: {len(positions) if ok_p and isinstance(positions, list) else 0}\n"
                                    f"Available: ₹{funds.get('availabelBalance', 0) if ok_f else 0:.2f}"
                                )
                            except Exception:
                                logger.exception("daily MTM alert failed")

                # Re-entry poller during market hours
                if is_market_hours_ist():
                    async for uid in _all_active_users():
                        try:
                            cfg = await get_broker(uid)
                            if not cfg.access_token:
                                continue
                            dhan = get_dhan(cfg)
                            ok, orders = await dhan.list_super_orders()
                            if not ok or not isinstance(orders, list):
                                continue
                            for o in orders:
                                corr = o.get("correlationId") or ""
                                if not corr.startswith("algo-"):
                                    continue
                                sid_short = corr.split("-")[1] if "-" in corr else ""
                                for leg in (o.get("legDetails") or []):
                                    if leg.get("orderStatus") != "TRIGGERED" or (leg.get("triggeredQuantity") or 0) <= 0:
                                        continue
                                    leg_name = leg.get("legName")
                                    key = f"reentry_done:{o.get('orderId')}:{leg_name}"
                                    if await db.scheduler_marks.find_one({"_id": key}):
                                        continue
                                    strategy = await db.strategies.find_one({"user_id": uid, "id": {"$regex": f"^{sid_short}"}}, {"_id": 0})
                                    if not strategy:
                                        continue
                                    wants = (strategy.get("re_entry_on_sl") and leg_name == "STOP_LOSS_LEG") or (strategy.get("re_entry_on_target") and leg_name == "TARGET_LEG")
                                    if not wants:
                                        continue
                                    # Max re-entry guard: -1 = unlimited, 0 = disabled, N = cap
                                    max_re = int(strategy.get("max_reentries", 5) or 0)
                                    used = int(strategy.get("reentry_count", 0) or 0)
                                    if max_re == 0:
                                        continue  # re-entry disabled
                                    if max_re > 0 and used >= max_re:
                                        # Cap reached — stop re-entering, mark strategy STOPPED, alert
                                        await db.strategies.update_one(
                                            {"id": strategy["id"], "user_id": uid},
                                            {"$set": {"status": "STOPPED", "updated_at": datetime.now(timezone.utc).isoformat()}},
                                        )
                                        await log_event(uid, "INFO", f"Re-entry cap reached ({used}/{max_re}) for {strategy.get('name')} — strategy stopped", strategy_id=strategy["id"])
                                        cfg_tg = await get_broker(uid)
                                        tg = TelegramService(cfg_tg.telegram_bot_token, cfg_tg.telegram_chat_id)
                                        if cfg_tg.telegram_enabled and tg.is_configured():
                                            await tg.send(f"🛑 <b>Re-entry cap reached</b>\n{strategy.get('name')} · {used}/{max_re} used\nStrategy stopped.")
                                        continue
                                    # Grace period: wait N seconds after first seeing the trigger before re-deploying.
                                    # This prevents whipsaw re-entries on price spikes.
                                    grace = int(strategy.get("reentry_grace_seconds", 0) or 0)
                                    if grace > 0:
                                        seen_key = f"reentry_seen:{o.get('orderId')}:{leg_name}"
                                        seen_mark = await db.scheduler_marks.find_one({"_id": seen_key})
                                        now_utc = datetime.now(timezone.utc)
                                        if not seen_mark:
                                            # First time we see this trigger — record & skip this tick
                                            await db.scheduler_marks.insert_one({"_id": seen_key, "ts": now_utc.isoformat()})
                                            logger.info(f"Re-entry grace ({grace}s) started for {strategy.get('name')} {leg_name}")
                                            continue
                                        try:
                                            seen_at = datetime.fromisoformat(seen_mark["ts"].replace("Z", "+00:00"))
                                        except Exception:
                                            seen_at = now_utc
                                        elapsed = (now_utc - seen_at).total_seconds()
                                        if elapsed < grace:
                                            # Still within grace window — skip
                                            continue
                                    # Atomically mark this trigger as processed AND increment counter
                                    await db.scheduler_marks.insert_one({"_id": key, "ts": datetime.now(timezone.utc).isoformat()})
                                    await db.strategies.update_one(
                                        {"id": strategy["id"], "user_id": uid},
                                        {"$inc": {"reentry_count": 1}, "$set": {"updated_at": datetime.now(timezone.utc).isoformat()}},
                                    )
                                    new_count = used + 1
                                    reason = "SL" if leg_name == "STOP_LOSS_LEG" else "Target"
                                    logger.info(f"Re-entry #{new_count}/{max_re if max_re>0 else '∞'} for {strategy.get('name')} after {reason} hit")
                                    cfg_tg = await get_broker(uid)
                                    tg = TelegramService(cfg_tg.telegram_bot_token, cfg_tg.telegram_chat_id)
                                    if cfg_tg.telegram_enabled and tg.is_configured():
                                        await tg.send(
                                            f"🔄 <b>Re-Entry #{new_count}"
                                            f"{'/' + str(max_re) if max_re > 0 else ''}</b>\n"
                                            f"{strategy.get('name')} · {reason} hit\n"
                                            f"Re-deploying at ₹{strategy.get('entry_price')}…"
                                        )
                                    try:
                                        await _deploy_strategy_internal(strategy["id"], uid)
                                    except Exception:
                                        logger.exception("re-deploy failed")
                        except Exception:
                            logger.exception("user poller error")
            except Exception:
                logger.exception("scheduler tick failed")
            await asyncio.sleep(5)


scheduler: MultiTenantScheduler | None = None
tg_bot: TelegramBot | None = None


async def _pnl_for_user(user_id: str):
    cfg = await get_broker(user_id)
    dhan = get_dhan(cfg)
    ok_p, positions = await dhan.get_positions()
    ok_f, funds = await dhan.get_funds()
    realized = unrealized = 0.0
    count = 0
    if ok_p and isinstance(positions, list):
        for p in positions:
            realized += p.get("realizedProfit", 0) or 0
            unrealized += p.get("unrealizedProfit", 0) or 0
        count = len(positions)
    avail = (funds or {}).get("availabelBalance", 0) if ok_f else 0
    return {"realized": realized, "unrealized": unrealized, "total": realized + unrealized, "count": count, "funds": avail}


async def _deploy_all_for_user(user_id: str):
    rows = await db.strategies.find({"user_id": user_id, "status": {"$in": ["DRAFT", "STOPPED", "ERROR"]}}, {"_id": 0}).to_list(50)
    results = []
    for r in rows:
        try:
            res = await _deploy_strategy_internal(r["id"], user_id)
            results.append({"id": r["id"], "name": r["name"], "ok": True, "status": res["status"]})
        except Exception as e:
            results.append({"id": r["id"], "name": r["name"], "ok": False, "error": str(e)})
    return {"deployed": results, "count": len(results)}


async def _kill_switch_for_user(user_id: str, enable: bool):
    await db.broker_config.update_one({"user_id": user_id, "broker": "dhan"}, {"$set": {"kill_switch": enable}}, upsert=True)
    if enable:
        cfg = await get_broker(user_id)
        dhan = get_dhan(cfg)
        ok, orders = await dhan.list_super_orders()
        if ok and isinstance(orders, list):
            for o in orders:
                if o.get("orderStatus") in ("PENDING", "TRANSIT", "PART_TRADED"):
                    await dhan.cancel_super_order(o["orderId"], "ENTRY_LEG")


async def _auto_token_for_user(user_id: str):
    cfg = await get_broker(user_id)
    if not cfg.dhan_client_id or not cfg.broker_pin or not cfg.totp_secret:
        raise Exception("Credentials incomplete")
    totp_code = pyotp.TOTP(cfg.totp_secret.replace(" ", "")).now()
    async with httpx.AsyncClient(timeout=20) as c:
        r = await c.post("https://auth.dhan.co/app/generateAccessToken",
                         params={"dhanClientId": cfg.dhan_client_id, "pin": cfg.broker_pin, "totp": totp_code})
    if r.status_code >= 400:
        raise Exception(f"Dhan rejected: {r.status_code}")
    data = r.json()
    new_token = data.get("accessToken")
    if not new_token:
        raise Exception("Missing accessToken in response")
    await db.broker_config.update_one(
        {"user_id": user_id, "broker": "dhan"},
        {"$set": {"access_token": encrypt(new_token), "updated_at": datetime.now(timezone.utc).isoformat()}},
        upsert=True,
    )
    return {"ok": True, "expiryTime": data.get("expiryTime")}


async def _get_user_by_id(user_id: str):
    u = await db.users.find_one({"id": user_id}, {"_id": 0, "password_hash": 0})
    return u


async def _deploy_one_for_user(user_id: str, strategy_id: str):
    """Deploy a single strategy by ID for a specific user."""
    return await _deploy_strategy_internal(strategy_id, user_id)


async def _exit_one_for_user(user_id: str, strategy_id: str):
    """Square-off a single strategy by ID for a specific user."""
    cfg = await get_broker(user_id)
    dhan = get_dhan(cfg)
    ok, orders = await dhan.list_super_orders()
    cancelled = []
    if ok and isinstance(orders, list):
        for o in orders:
            if (o.get("correlationId") or "").startswith(f"algo-{strategy_id[:8]}") and o.get("orderStatus") in ("PENDING", "TRANSIT", "PART_TRADED"):
                await dhan.cancel_super_order(o["orderId"], "ENTRY_LEG")
                cancelled.append(o["orderId"])
    await db.strategies.update_one({"id": strategy_id, "user_id": user_id}, {"$set": {"status": "STOPPED"}})
    await log_event(user_id, "INFO", f"Strategy {strategy_id} exit via Telegram — cancelled {len(cancelled)} orders", strategy_id=strategy_id)
    return {"ok": True, "cancelled": cancelled}


async def _set_mode_for_user(user_id: str, mode: str):
    """Switch a user's broker mode between LIVE and PAPER via Telegram."""
    if mode not in ("LIVE", "PAPER"):
        raise ValueError("mode must be LIVE or PAPER")
    await db.broker_config.update_one(
        {"user_id": user_id, "broker": "dhan"},
        {"$set": {"mode": mode, "updated_at": datetime.now(timezone.utc).isoformat()}},
        upsert=True,
    )
    await log_event(user_id, "INFO", f"Mode switched to {mode} via Telegram")
    return {"ok": True, "mode": mode}


@api_router.get("/pnl/summary")
async def pnl_summary(user: dict = Depends(current_user)):
    return await _pnl_for_user(user["id"])


# ---------- App startup ----------
app.include_router(api_router)
app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=os.environ.get("CORS_ORIGINS", "*").split(","),
    allow_methods=["*"],
    allow_headers=["*"],
)


async def seed_admin():
    email = os.environ.get("ADMIN_EMAIL", "").lower().strip()
    pwd = os.environ.get("ADMIN_PASSWORD", "")
    if not email or not pwd:
        return
    existing = await db.users.find_one({"email": email})
    if not existing:
        admin = User(email=email, name="Admin", role="admin", subscription_active=True,
                     subscription_end_at=(datetime.now(timezone.utc) + timedelta(days=3650)).isoformat())
        doc = admin.model_dump()
        doc["password_hash"] = hash_password(pwd)
        await db.users.insert_one(doc)
        logger.info(f"Seeded admin user {email}")
    elif not verify_password(pwd, existing.get("password_hash", "")):
        await db.users.update_one({"email": email}, {"$set": {"password_hash": hash_password(pwd), "role": "admin", "subscription_active": True}})
        logger.info(f"Updated admin password for {email}")


async def migrate_legacy_broker_config():
    """Move legacy single-tenant broker config (no user_id) to admin user, or seed admin broker from env."""
    legacy = await db.broker_config.find_one({"user_id": {"$in": [None, ""]}})
    if legacy:
        admin = await db.users.find_one({"role": "admin"})
        if admin:
            await db.broker_config.update_one({"_id": legacy["_id"]}, {"$set": {"user_id": admin["id"]}})
            logger.info(f"Migrated legacy broker config to admin {admin['id']}")
        return
    # Seed admin broker config from env if missing
    admin = await db.users.find_one({"role": "admin"})
    if not admin:
        return
    existing = await db.broker_config.find_one({"user_id": admin["id"]})
    if existing:
        return
    if not os.environ.get("BROKER_CLIENT_ID") or not os.environ.get("BROKER_ACCESS_TOKEN"):
        return
    seed = {
        "user_id": admin["id"], "broker": "dhan",
        "dhan_client_id": os.environ.get("BROKER_CLIENT_ID", ""),
        "access_token": os.environ.get("BROKER_ACCESS_TOKEN", ""),
        "totp_secret": os.environ.get("BROKER_TOTP_SECRET", ""),
        "broker_pin": os.environ.get("BROKER_PIN", ""),
        "consumer_key": "", "consumer_secret": "",
        "mode": "PAPER", "auto_square_off": os.environ.get("AUTO_SQUARE_OFF_TIME", "15:15"),
        "max_loss": -5000.0, "max_profit": 10000.0, "kill_switch": False,
        "telegram_bot_token": os.environ.get("TELEGRAM_BOT_TOKEN", ""),
        "telegram_chat_id": os.environ.get("TELEGRAM_CHAT_ID", ""),
        "telegram_enabled": bool(os.environ.get("TELEGRAM_BOT_TOKEN")),
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.broker_config.update_one(
        {"user_id": admin["id"], "broker": "dhan"},
        {"$set": _encrypt_for_storage(seed)},
        upsert=True,
    )
    logger.info(f"Seeded admin broker_config from env for client {seed['dhan_client_id']}")


@app.on_event("startup")
async def startup():
    global scheduler, tg_bot
    await db.users.create_index("email", unique=True)
    await db.strategies.create_index("user_id")
    await db.broker_config.create_index([("user_id", 1), ("broker", 1)], unique=True)
    await db.trade_logs.create_index("user_id")
    await seed_admin()
    await migrate_legacy_broker_config()
    asyncio.create_task(scrip.ensure_loaded())
    scheduler = MultiTenantScheduler()
    scheduler.start()
    tg_bot = TelegramBot(
        db=db,
        deploy_all_fn=_deploy_all_for_user,
        kill_switch_fn=_kill_switch_for_user,
        pnl_fn=_pnl_for_user,
        auto_token_fn=_auto_token_for_user,
        get_chat_user_fn=_get_user_by_id,
        deploy_one_fn=_deploy_one_for_user,
        exit_one_fn=_exit_one_for_user,
        set_mode_fn=_set_mode_for_user,
    )
    tg_bot.start()
    logger.info(f"{os.environ.get('APP_NAME', 'Rachi Algo Console')} started · multi-tenant · scheduler + tg-bot ON")


@app.on_event("shutdown")
async def shutdown():
    if scheduler:
        scheduler.stop()
    if tg_bot:
        tg_bot.stop()
    client.close()

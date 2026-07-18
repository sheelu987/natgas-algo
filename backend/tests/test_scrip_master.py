"""Tests for scrip_master symbol resolution — ensures NIFTY does NOT match FINNIFTY.

Run:
    cd /app/backend && python -m pytest tests/test_scrip_master.py -v
"""
from __future__ import annotations
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from services.scrip_master import ScripMaster


def _build_fake_rows():
    """Mimic a few rows of Dhan's scrip CSV with the columns find_option reads."""
    from datetime import date, timedelta
    common = {
        "INSTRUMENT": "OPTIDX",
    }
    # Always use a future expiry so the date-filter doesn't drop them
    EXPIRY = (date.today() + timedelta(days=30)).isoformat()
    rows = []
    # NIFTY 24500 CE expiry 2026-02-26
    rows.append({**common,
                 "UNDERLYING_SYMBOL": "NIFTY",
                 "SM_SYMBOL_NAME": "NIFTY",
                 "SYMBOL_NAME": "NIFTY",
                 "UNDERLYING": "NIFTY",
                 "OPTION_TYPE": "CE",
                 "STRIKE_PRICE": "24500",
                 "SM_EXPIRY_DATE": EXPIRY,
                 "SECURITY_ID": "111111",
                 "LOT_SIZE": "75",
                 "SEM_TRADING_SYMBOL": "NIFTY 26 FEB 24500 CE"})
    # FINNIFTY 24500 CE expiry same date
    rows.append({**common,
                 "UNDERLYING_SYMBOL": "FINNIFTY",
                 "SM_SYMBOL_NAME": "FINNIFTY",
                 "SYMBOL_NAME": "FINNIFTY",
                 "UNDERLYING": "FINNIFTY",
                 "OPTION_TYPE": "CE",
                 "STRIKE_PRICE": "24500",
                 "SM_EXPIRY_DATE": EXPIRY,
                 "SECURITY_ID": "222222",
                 "LOT_SIZE": "65",
                 "SEM_TRADING_SYMBOL": "FINNIFTY 26 FEB 24500 CE"})
    # MIDCPNIFTY 24500 CE same date
    rows.append({**common,
                 "UNDERLYING_SYMBOL": "MIDCPNIFTY",
                 "SM_SYMBOL_NAME": "MIDCPNIFTY",
                 "SYMBOL_NAME": "MIDCPNIFTY",
                 "UNDERLYING": "MIDCPNIFTY",
                 "OPTION_TYPE": "CE",
                 "STRIKE_PRICE": "24500",
                 "SM_EXPIRY_DATE": EXPIRY,
                 "SECURITY_ID": "333333",
                 "LOT_SIZE": "120",
                 "SEM_TRADING_SYMBOL": "MIDCPNIFTY 26 FEB 24500 CE"})
    # BANKNIFTY 50000 CE
    rows.append({**common,
                 "UNDERLYING_SYMBOL": "BANKNIFTY",
                 "SM_SYMBOL_NAME": "BANKNIFTY",
                 "SYMBOL_NAME": "BANKNIFTY",
                 "UNDERLYING": "BANKNIFTY",
                 "OPTION_TYPE": "CE",
                 "STRIKE_PRICE": "50000",
                 "SM_EXPIRY_DATE": EXPIRY,
                 "SECURITY_ID": "444444",
                 "LOT_SIZE": "30",
                 "SEM_TRADING_SYMBOL": "BANKNIFTY 26 FEB 50000 CE"})
    return rows


def _make_sm():
    sm = ScripMaster()
    sm._rows = _build_fake_rows()
    return sm


def test_nifty_does_not_match_finnifty():
    sm = _make_sm()
    res = sm.find_option(underlying="NIFTY", segment="NSE_FNO", strike=24500, option_type="CE")
    assert res is not None, "NIFTY 24500 CE should be found"
    assert res["security_id"] == "111111", f"Expected NIFTY security_id 111111, got {res['security_id']}"
    assert res["lot_size"] == 75


def test_finnifty_matches_only_finnifty():
    sm = _make_sm()
    res = sm.find_option(underlying="FINNIFTY", segment="NSE_FNO", strike=24500, option_type="CE")
    assert res is not None
    assert res["security_id"] == "222222"
    assert res["lot_size"] == 65


def test_midcpnifty_matches_only_midcpnifty():
    sm = _make_sm()
    res = sm.find_option(underlying="MIDCPNIFTY", segment="NSE_FNO", strike=24500, option_type="CE")
    assert res is not None
    assert res["security_id"] == "333333"
    assert res["lot_size"] == 120


def test_banknifty_matches_only_banknifty():
    sm = _make_sm()
    res = sm.find_option(underlying="BANKNIFTY", segment="NSE_FNO", strike=50000, option_type="CE")
    assert res is not None
    assert res["security_id"] == "444444"
    assert res["lot_size"] == 30


def test_nifty_with_wrong_strike_returns_none():
    sm = _make_sm()
    res = sm.find_option(underlying="NIFTY", segment="NSE_FNO", strike=99999, option_type="CE")
    assert res is None


def test_unknown_underlying_returns_none():
    sm = _make_sm()
    res = sm.find_option(underlying="GIBBERISH", segment="NSE_FNO", strike=24500, option_type="CE")
    assert res is None



# ---------- find_nearest_future tests ----------

def test_nearest_future_natgas():
    """NATURALGAS nearest-future fallback for MCX commodities."""
    from datetime import date, timedelta
    from services.scrip_master import ScripMaster
    sm = ScripMaster()
    near = (date.today() + timedelta(days=15)).isoformat()
    far = (date.today() + timedelta(days=60)).isoformat()
    sm._rows = [
        {"INSTRUMENT": "FUTCOM", "UNDERLYING_SYMBOL": "NATURALGAS", "SYMBOL_NAME": "NATURALGAS",
         "SM_EXPIRY_DATE": far, "SECURITY_ID": "999", "EXCH_ID": "MCX"},
        {"INSTRUMENT": "FUTCOM", "UNDERLYING_SYMBOL": "NATURALGAS", "SYMBOL_NAME": "NATURALGAS",
         "SM_EXPIRY_DATE": near, "SECURITY_ID": "888", "EXCH_ID": "MCX"},
    ]
    res = sm.find_nearest_future("NATURALGAS")
    assert res is not None
    assert res["security_id"] == "888"  # nearer expiry chosen
    assert res["exchange_segment"] == "MCX_COMM"


def test_nearest_future_skips_expired():
    from datetime import date, timedelta
    from services.scrip_master import ScripMaster
    sm = ScripMaster()
    past = (date.today() - timedelta(days=5)).isoformat()
    future = (date.today() + timedelta(days=30)).isoformat()
    sm._rows = [
        {"INSTRUMENT": "FUTCOM", "UNDERLYING_SYMBOL": "CRUDEOIL", "SYMBOL_NAME": "CRUDEOIL",
         "SM_EXPIRY_DATE": past, "SECURITY_ID": "111", "EXCH_ID": "MCX"},
        {"INSTRUMENT": "FUTCOM", "UNDERLYING_SYMBOL": "CRUDEOIL", "SYMBOL_NAME": "CRUDEOIL",
         "SM_EXPIRY_DATE": future, "SECURITY_ID": "222", "EXCH_ID": "MCX"},
    ]
    res = sm.find_nearest_future("CRUDEOIL")
    assert res["security_id"] == "222"


def test_nearest_future_no_match_returns_none():
    from services.scrip_master import ScripMaster
    sm = ScripMaster()
    sm._rows = []
    assert sm.find_nearest_future("NATURALGAS") is None


# ---------- list_option_strikes tests ----------

def test_list_option_strikes_basic():
    """MCX-style option chain listing: multiple strikes, all CE, one expiry."""
    from datetime import date, timedelta
    from services.scrip_master import ScripMaster
    sm = ScripMaster()
    exp = (date.today() + timedelta(days=30)).isoformat()
    sm._rows = [
        {"INSTRUMENT": "OPTFUT", "UNDERLYING_SYMBOL": "NATURALGAS", "SM_SYMBOL_NAME": "NATURALGAS",
         "SYMBOL_NAME": "NATURALGAS", "UNDERLYING": "NATURALGAS",
         "OPTION_TYPE": "CE", "STRIKE_PRICE": str(strike), "SM_EXPIRY_DATE": exp,
         "SECURITY_ID": f"NG{i}", "LOT_SIZE": "1"}
        for i, strike in enumerate([250, 260, 270, 280, 290, 300])
    ]
    strikes = sm.list_option_strikes("NATURALGAS", "CE")
    assert len(strikes) == 6
    # sorted ascending by strike
    assert [s["strike"] for s in strikes] == [250, 260, 270, 280, 290, 300]
    # all lot_size populated
    assert all(s["lot_size"] == 1 for s in strikes)


def test_list_option_strikes_filters_wrong_type():
    """Ensures CE query does NOT return PE rows."""
    from datetime import date, timedelta
    from services.scrip_master import ScripMaster
    sm = ScripMaster()
    exp = (date.today() + timedelta(days=30)).isoformat()
    sm._rows = [
        {"INSTRUMENT": "OPTFUT", "UNDERLYING_SYMBOL": "CRUDEOIL", "SM_SYMBOL_NAME": "CRUDEOIL",
         "SYMBOL_NAME": "CRUDEOIL", "UNDERLYING": "CRUDEOIL",
         "OPTION_TYPE": "CE", "STRIKE_PRICE": "7000", "SM_EXPIRY_DATE": exp,
         "SECURITY_ID": "C1", "LOT_SIZE": "1"},
        {"INSTRUMENT": "OPTFUT", "UNDERLYING_SYMBOL": "CRUDEOIL", "SM_SYMBOL_NAME": "CRUDEOIL",
         "SYMBOL_NAME": "CRUDEOIL", "UNDERLYING": "CRUDEOIL",
         "OPTION_TYPE": "PE", "STRIKE_PRICE": "7000", "SM_EXPIRY_DATE": exp,
         "SECURITY_ID": "P1", "LOT_SIZE": "1"},
    ]
    ce_strikes = sm.list_option_strikes("CRUDEOIL", "CE")
    pe_strikes = sm.list_option_strikes("CRUDEOIL", "PE")
    assert len(ce_strikes) == 1 and ce_strikes[0]["security_id"] == "C1"
    assert len(pe_strikes) == 1 and pe_strikes[0]["security_id"] == "P1"


def test_list_option_strikes_empty_on_no_match():
    from services.scrip_master import ScripMaster
    sm = ScripMaster()
    sm._rows = []
    assert sm.list_option_strikes("NATURALGAS", "CE") == []


# ---------- T1/T2/T3 auto-fill math (frontend logic mirror) ----------

def _auto_target(entry_price: float, target_gap: float, side: str, n: int) -> float:
    """Mirror of Console.jsx autoTarget() helper."""
    if not entry_price or not target_gap:
        return 0
    delta = n * target_gap
    return round(entry_price - delta if side == "SELL" else entry_price + delta, 2)


def test_autotarget_buy():
    assert _auto_target(120, 5, "BUY", 1) == 125
    assert _auto_target(120, 5, "BUY", 2) == 130
    assert _auto_target(120, 5, "BUY", 3) == 135


def test_autotarget_sell():
    assert _auto_target(120, 5, "SELL", 1) == 115
    assert _auto_target(120, 5, "SELL", 2) == 110
    assert _auto_target(120, 5, "SELL", 3) == 105


def test_autotarget_zero_when_missing_inputs():
    assert _auto_target(0, 5, "BUY", 1) == 0
    assert _auto_target(120, 0, "BUY", 1) == 0


# ---------- Quantity split with zero-pct legs (single-target support) ----------

def _split_qty_v2(total_qty: int, mode: str, t1_pct: float, t2_pct: float, t3_pct: float) -> tuple[int, int, int]:
    """Mirror of updated server.py qty split (with zero-pct support)."""
    total_qty = max(1, int(total_qty))
    if mode == "EQUAL":
        q1 = total_qty // 3
        q2 = total_qty // 3
        q3 = total_qty - q1 - q2
        return q1, q2, q3
    q1 = int(round(total_qty * t1_pct / 100)) if t1_pct > 0 else 0
    q2 = int(round(total_qty * t2_pct / 100)) if t2_pct > 0 else 0
    q3 = int(round(total_qty * t3_pct / 100)) if t3_pct > 0 else 0
    diff = total_qty - (q1 + q2 + q3)
    if diff != 0:
        largest = max(("q3", q3), ("q2", q2), ("q1", q1), key=lambda x: x[1])[0]
        if largest == "q1":
            q1 += diff
        elif largest == "q2":
            q2 += diff
        else:
            q3 += diff
    if q1 + q2 + q3 <= 0:
        q1 = total_qty
    return q1, q2, q3


def test_split_single_target_100_pct():
    """Single target: t1=100%, t2=0, t3=0 → all qty goes to T1."""
    q1, q2, q3 = _split_qty_v2(1, "PERCENT", 100, 0, 0)
    assert (q1, q2, q3) == (1, 0, 0)


def test_split_two_targets_50_50():
    q1, q2, q3 = _split_qty_v2(2, "PERCENT", 50, 50, 0)
    assert (q1, q2, q3) == (1, 1, 0)


def test_split_three_targets_25_25_50_qty_4():
    q1, q2, q3 = _split_qty_v2(4, "PERCENT", 25, 25, 50)
    assert (q1, q2, q3) == (1, 1, 2)


def test_split_all_zero_pct_falls_back_to_t3():
    """If user sets all pcts to 0, `max` ties go to last item (q3) — qty still placed, not skipped."""
    q1, q2, q3 = _split_qty_v2(3, "PERCENT", 0, 0, 0)
    assert q1 + q2 + q3 == 3
    assert q3 == 3  # ties in max() → q3 (first in the tuple list) gets the diff


# ---------- Max Re-entries guard ----------

def _should_reenter(re_entry_on_sl: bool, re_entry_on_target: bool, leg_name: str,
                   max_reentries: int, reentry_count: int) -> tuple[bool, str]:
    """Mirror of server.py max_reentries guard logic. Returns (should_reenter, reason)."""
    wants = (re_entry_on_sl and leg_name == "STOP_LOSS_LEG") or \
            (re_entry_on_target and leg_name == "TARGET_LEG")
    if not wants:
        return False, "disabled-for-leg"
    if max_reentries == 0:
        return False, "disabled-globally"
    if max_reentries > 0 and reentry_count >= max_reentries:
        return False, "cap-reached"
    return True, "ok"


def test_reentry_unlimited():
    """max_reentries=-1 → always allow."""
    for used in [0, 5, 50, 1000]:
        allow, _ = _should_reenter(True, False, "STOP_LOSS_LEG", -1, used)
        assert allow


def test_reentry_disabled_when_max_zero():
    allow, reason = _should_reenter(True, False, "STOP_LOSS_LEG", 0, 0)
    assert not allow and reason == "disabled-globally"


def test_reentry_cap_reached():
    allow, reason = _should_reenter(True, False, "STOP_LOSS_LEG", 5, 5)
    assert not allow and reason == "cap-reached"


def test_reentry_below_cap():
    for used in [0, 1, 2, 3, 4]:
        allow, _ = _should_reenter(True, False, "STOP_LOSS_LEG", 5, used)
        assert allow


def test_reentry_only_on_sl_not_target():
    # re_entry_on_sl=True, re_entry_on_target=False → SL leg re-enters, target leg does not
    allow_sl, _ = _should_reenter(True, False, "STOP_LOSS_LEG", 5, 0)
    allow_tgt, reason = _should_reenter(True, False, "TARGET_LEG", 5, 0)
    assert allow_sl
    assert not allow_tgt and reason == "disabled-for-leg"


# ---------- Grace period logic ----------

def _grace_check(grace_seconds: int, elapsed_seconds: float, has_seen_mark: bool) -> str:
    """Mirror of server.py grace period logic. Returns 'record-and-wait', 'wait', or 'proceed'."""
    if grace_seconds <= 0:
        return "proceed"  # no grace
    if not has_seen_mark:
        return "record-and-wait"
    if elapsed_seconds < grace_seconds:
        return "wait"
    return "proceed"


def test_grace_zero_seconds_proceeds_immediately():
    assert _grace_check(0, 0, False) == "proceed"


def test_grace_first_seen_records_and_waits():
    assert _grace_check(30, 0, False) == "record-and-wait"


def test_grace_still_waiting():
    assert _grace_check(30, 10, True) == "wait"
    assert _grace_check(30, 29, True) == "wait"


def test_grace_elapsed_proceeds():
    assert _grace_check(30, 30, True) == "proceed"
    assert _grace_check(30, 45, True) == "proceed"


def test_grace_negative_treated_as_zero():
    # negative grace shouldn't block — treat as no-grace
    assert _grace_check(-5, 0, False) == "proceed"

    from services.scrip_master import ScripMaster
    sm = ScripMaster()
    sm._rows = []
    assert sm.find_nearest_future("NATURALGAS") is None
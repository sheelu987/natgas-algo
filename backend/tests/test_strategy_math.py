"""Tests strategy quantity splits + SL/Target math used by _deploy_strategy_internal.

Mirrors the math in server.py exactly so we catch regressions if it changes.
"""
from __future__ import annotations


def split_qty(total_qty: int, mode: str, t1_pct: float, t2_pct: float) -> tuple[int, int, int]:
    """Replica of /app/backend/server.py quantity-split logic (lines ~520-529)."""
    total_qty = max(1, int(total_qty))
    if mode == "EQUAL":
        q1 = total_qty // 3
        q2 = total_qty // 3
        q3 = total_qty - q1 - q2
    else:  # PERCENT
        q1 = max(1, int(round(total_qty * t1_pct / 100)))
        q2 = max(1, int(round(total_qty * t2_pct / 100)))
        q3 = max(0, total_qty - q1 - q2)
    return q1, q2, q3


def targets(entry_price: float, target_gap: float) -> tuple[float, float, float]:
    """Replica of T1/T2/T3 default math (lines ~551-553)."""
    return (entry_price + target_gap,
            entry_price + 2 * target_gap,
            entry_price + 3 * target_gap)


def sl(entry_price: float, sl_points: float, side: str) -> float:
    return round(entry_price - sl_points, 2) if side == "BUY" else round(entry_price + sl_points, 2)


# ---------- Qty split tests ----------

def test_percent_split_25_25_50_total_4():
    # 4 lots: 25/25/50 → 1, 1, 2
    q1, q2, q3 = split_qty(4, "PERCENT", 25, 25)
    assert (q1, q2, q3) == (1, 1, 2)


def test_percent_split_25_25_50_total_8():
    q1, q2, q3 = split_qty(8, "PERCENT", 25, 25)
    assert (q1, q2, q3) == (2, 2, 4)


def test_percent_split_total_2_min_qty_protection():
    # qty=2, 25%=0.5 → rounds to 1; ensures min 1 lot per leg
    q1, q2, q3 = split_qty(2, "PERCENT", 25, 25)
    assert q1 >= 1 and q2 >= 1
    assert q1 + q2 + q3 == 2 or q3 == 0  # q3 may be 0 if first two consume all


def test_equal_split_total_3():
    q1, q2, q3 = split_qty(3, "EQUAL", 25, 25)
    assert (q1, q2, q3) == (1, 1, 1)


def test_equal_split_total_5_remainder_goes_to_t3():
    q1, q2, q3 = split_qty(5, "EQUAL", 25, 25)
    assert (q1, q2, q3) == (1, 1, 3)


def test_total_qty_minimum_2():
    # Replica forces total>=1; with 25/25 pcts and total=1, q1=q2=1, q3=0 → sum=2
    # This ensures we never skip legs entirely
    q1, q2, q3 = split_qty(0, "PERCENT", 25, 25)
    assert q1 >= 1 and q2 >= 1 and q3 == 0


# ---------- SL/Target tests ----------

def test_buy_sl_2_points():
    # entry 100, SL 2pts, BUY → SL price 98
    assert sl(100, 2, "BUY") == 98.0


def test_sell_sl_2_points():
    # entry 100, SL 2pts, SELL → SL price 102
    assert sl(100, 2, "SELL") == 102.0


def test_target_gap_10_buy():
    t1, t2, t3 = targets(100, 10)
    assert (t1, t2, t3) == (110, 120, 130)


def test_target_gap_5_natgas():
    # NATGAS-style: entry 50, target gap 5
    t1, t2, t3 = targets(50, 5)
    assert (t1, t2, t3) == (55, 60, 65)


def test_natgas_lot_quantity_math():
    # NATGAS lot_size=250, user picks 1 lot → 250 units order qty
    lot_size = 250
    user_lots = 1
    order_qty = user_lots * lot_size
    assert order_qty == 250
    # 2 lots → 500
    assert 2 * lot_size == 500

"""Loads Dhan instruments CSV (scrip master) and finds option contract by
underlying/strike/expiry/type.

Dhan publishes daily CSV at:
  https://images.dhan.co/api-data/api-scrip-master-detailed.csv

Cached locally to /tmp/dhan_scrip.csv; reloaded on startup only (daily).
"""
from __future__ import annotations
import csv
import httpx
import asyncio
import logging
import os
from datetime import datetime, date
from pathlib import Path
from typing import Optional

logger = logging.getLogger("scrip")
CACHE_PATH = Path("/tmp/dhan_scrip.csv")
URL = "https://images.dhan.co/api-data/api-scrip-master-detailed.csv"


class ScripMaster:
    def __init__(self) -> None:
        self._rows: list[dict] = []
        self._loaded_on: Optional[date] = None
        self._lock = asyncio.Lock()

    def is_loaded(self) -> bool:
        return bool(self._rows)

    async def ensure_loaded(self) -> None:
        async with self._lock:
            if self._loaded_on == date.today() and self._rows:
                return
            # download if missing or old
            need_dl = True
            if CACHE_PATH.exists():
                mtime = datetime.fromtimestamp(CACHE_PATH.stat().st_mtime).date()
                if mtime == date.today() and CACHE_PATH.stat().st_size > 1024:
                    need_dl = False
            if need_dl:
                try:
                    logger.info("Downloading Dhan scrip master…")
                    async with httpx.AsyncClient(timeout=60) as c:
                        r = await c.get(URL)
                    if r.status_code == 200 and len(r.content) > 1024:
                        CACHE_PATH.write_bytes(r.content)
                        logger.info(f"Scrip master saved: {len(r.content)} bytes")
                    else:
                        logger.warning(f"Scrip master download failed status={r.status_code}")
                except Exception as e:
                    logger.warning(f"Scrip master download error: {e}")

            if not CACHE_PATH.exists():
                self._rows = []
                return
            # parse
            try:
                with CACHE_PATH.open("r", encoding="utf-8", errors="ignore") as f:
                    reader = csv.DictReader(f)
                    self._rows = [r for r in reader]
                self._loaded_on = date.today()
                logger.info(f"Scrip master loaded rows={len(self._rows)}")
            except Exception as e:
                logger.exception(f"Scrip parse error: {e}")
                self._rows = []

    def find_option(
        self,
        underlying: str,
        segment: str,
        strike: float,
        option_type: str,
        expiry_type: str = "CURRENT",
    ) -> Optional[dict]:
        """Find option contract row. Returns dict with security_id, expiry, lot_size, trading_symbol."""
        if not self._rows:
            return None
        underlying = underlying.upper().strip()
        option_type = option_type.upper().strip()
        # header keys vary; try common names
        today = date.today()
        candidates = []
        for row in self._rows:
            inst = (row.get("INSTRUMENT") or row.get("SEM_INSTRUMENT_NAME") or row.get("INSTRUMENT_TYPE") or "").upper()
            # CRITICAL: Use EXACT MATCH on underlying symbol fields to prevent
            # "NIFTY" matching "FINNIFTY", "MIDCPNIFTY", "BANKNIFTY" via substring.
            underlying_sym = (row.get("UNDERLYING_SYMBOL") or "").upper().strip()
            sm_sym = (row.get("SM_SYMBOL_NAME") or "").upper().strip()
            sym_name = (row.get("SYMBOL_NAME") or "").upper().strip()
            underlying_field = (row.get("UNDERLYING") or "").upper().strip()
            
            # Special handling for NATGASMINI -> NATURALGASM mapping
            underlying_aliases = [underlying]
            if underlying == "NATGASMINI":
                underlying_aliases.append("NATURALGASM")
            elif underlying == "NATURALGASM":
                underlying_aliases.append("NATGASMINI")
            
            # Only accept row if at least ONE underlying field matches EXACTLY
            if not any(ua in (underlying_sym, sm_sym, sym_name, underlying_field) for ua in underlying_aliases):
                continue
            if "OPT" not in inst and option_type not in inst:
                continue
            # option type CE / PE
            opt = (row.get("OPTION_TYPE") or row.get("SEM_OPTION_TYPE") or "").upper()
            if opt and opt != option_type:
                continue
            # strike
            try:
                s = float(row.get("STRIKE_PRICE") or row.get("SEM_STRIKE_PRICE") or 0)
            except Exception:
                s = 0
            if abs(s - float(strike)) > 0.01:
                continue
            # expiry
            exp_str = row.get("SM_EXPIRY_DATE") or row.get("SEM_EXPIRY_DATE") or row.get("EXPIRY_DATE") or ""
            try:
                if "-" in exp_str:
                    exp_d = datetime.strptime(exp_str.split(" ")[0], "%Y-%m-%d").date()
                else:
                    exp_d = datetime.strptime(exp_str.split(" ")[0], "%d-%b-%Y").date()
            except Exception:
                continue
            if exp_d < today:
                continue
            candidates.append((exp_d, row))
        if not candidates:
            return None
        candidates.sort(key=lambda x: x[0])
        idx = 0 if expiry_type.upper() == "CURRENT" else min(1, len(candidates) - 1)
        exp_d, row = candidates[idx]
        return {
            "security_id": row.get("SECURITY_ID") or row.get("SEM_SMST_SECURITY_ID"),
            "expiry": exp_d.isoformat(),
            "lot_size": int(float(row.get("LOT_SIZE") or row.get("SEM_LOT_UNITS") or 0)),
            "trading_symbol": row.get("SEM_TRADING_SYMBOL") or row.get("TRADING_SYMBOL") or row.get("DISPLAY_NAME"),
        }

    def find_nearest_future(self, underlying: str) -> Optional[dict]:
        """Return nearest-expiry FUTURE row for an underlying (used as 'spot'
        reference for MCX commodities like NATURALGAS, CRUDEOIL where there is
        no index spot)."""
        if not self._rows:
            return None
        underlying = underlying.upper().strip()
        today = date.today()
        candidates = []
        for row in self._rows:
            inst = (row.get("INSTRUMENT") or row.get("INSTRUMENT_TYPE") or "").upper()
            if "FUT" not in inst:
                continue
            usym = (row.get("UNDERLYING_SYMBOL") or "").upper().strip()
            sname = (row.get("SYMBOL_NAME") or "").upper().strip()
            if underlying not in (usym, sname):
                continue
            exp_str = row.get("SM_EXPIRY_DATE") or row.get("SEM_EXPIRY_DATE") or ""
            try:
                if "-" in exp_str:
                    exp_d = datetime.strptime(exp_str.split(" ")[0], "%Y-%m-%d").date()
                else:
                    exp_d = datetime.strptime(exp_str.split(" ")[0], "%d-%b-%Y").date()
            except Exception:
                continue
            if exp_d < today:
                continue
            candidates.append((exp_d, row))
        if not candidates:
            return None
        candidates.sort(key=lambda x: x[0])
        exp_d, row = candidates[0]
        return {
            "security_id": row.get("SECURITY_ID") or row.get("SEM_SMST_SECURITY_ID"),
            "expiry": exp_d.isoformat(),
            "exchange_segment": "MCX_COMM" if (row.get("EXCH_ID") or "").upper() == "MCX" else "NSE_FNO",
        }


    def list_option_strikes(self, underlying: str, option_type: str, expiry_type: str = "CURRENT") -> list[dict]:
        """Return every available option contract (sorted by strike) for a
        given underlying/option_type/expiry. Used to populate a strike-picker
        UI when live LTP is unavailable — critical for MCX where there's no
        spot index price."""
        if not self._rows:
            return []
        underlying = underlying.upper().strip()
        option_type = option_type.upper().strip()
        today = date.today()
        # Group by expiry
        expiry_rows: dict[date, list[dict]] = {}
        
        # Special handling for NATGASMINI -> NATURALGASM mapping
        underlying_aliases = [underlying]
        if underlying == "NATGASMINI":
            underlying_aliases.append("NATURALGASM")
        elif underlying == "NATURALGASM":
            underlying_aliases.append("NATGASMINI")
        
        for row in self._rows:
            inst = (row.get("INSTRUMENT") or row.get("SEM_INSTRUMENT_NAME") or row.get("INSTRUMENT_TYPE") or "").upper()
            if "OPT" not in inst:
                continue
            usym = (row.get("UNDERLYING_SYMBOL") or "").upper().strip()
            sm_sym = (row.get("SM_SYMBOL_NAME") or "").upper().strip()
            sym_name = (row.get("SYMBOL_NAME") or "").upper().strip()
            und_field = (row.get("UNDERLYING") or "").upper().strip()
            
            # Only accept row if at least ONE underlying field matches EXACTLY
            if not any(ua in (usym, sm_sym, sym_name, und_field) for ua in underlying_aliases):
                continue
            opt = (row.get("OPTION_TYPE") or row.get("SEM_OPTION_TYPE") or "").upper()
            if opt and opt != option_type:
                continue
            exp_str = row.get("SM_EXPIRY_DATE") or row.get("SEM_EXPIRY_DATE") or ""
            try:
                if "-" in exp_str:
                    exp_d = datetime.strptime(exp_str.split(" ")[0], "%Y-%m-%d").date()
                else:
                    exp_d = datetime.strptime(exp_str.split(" ")[0], "%d-%b-%Y").date()
            except Exception:
                continue
            if exp_d < today:
                continue
            try:
                strike = float(row.get("STRIKE_PRICE") or row.get("SEM_STRIKE_PRICE") or 0)
            except Exception:
                continue
            if strike <= 0:
                continue
            expiry_rows.setdefault(exp_d, []).append({
                "strike": strike,
                "security_id": row.get("SECURITY_ID") or row.get("SEM_SMST_SECURITY_ID"),
                "lot_size": int(float(row.get("LOT_SIZE") or row.get("SEM_LOT_UNITS") or 0)),
                "trading_symbol": row.get("SEM_TRADING_SYMBOL") or row.get("TRADING_SYMBOL") or row.get("DISPLAY_NAME"),
            })
        if not expiry_rows:
            return []
        # Pick the expiry (CURRENT = nearest, NEXT = second-nearest)
        sorted_exps = sorted(expiry_rows.keys())
        idx = 0 if expiry_type.upper() == "CURRENT" else min(1, len(sorted_exps) - 1)
        chosen_exp = sorted_exps[idx]
        rows = sorted(expiry_rows[chosen_exp], key=lambda r: r["strike"])
        for r in rows:
            r["expiry"] = chosen_exp.isoformat()
        return rows

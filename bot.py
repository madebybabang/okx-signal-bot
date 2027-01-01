#!/usr/bin/env python3
from __future__ import annotations
"""
OKX Universal Futures/Spot Signal Bot (v3.1 ULTRA — 2-Way LONG / SHORT)
Synced with okx_ema_rsi_signal.pine (v3.1 ULTRA):
- Supports ANY pair on OKX (Perpetual Swap e.g. BTC-USDT-SWAP, Spot e.g. BTC-USDT)
- Auto-scan Top Volume pairs (--top N)
- Fixed EMA 200 calculation (fetches up to 300 candles instead of 120)
- Real Confluence Score (0-7) matching Pine Script v6 v3.1 ULTRA:
  * EMA 200 Major Trend (LTF)
  * MTF EMA 200 Confirmation (HTF, default 1H)
  * EMA Stack (EMA 9 > EMA 21 > EMA 50)
  * ADX (14) >= 18 + DMI (+DI / -DI) — Mandatory Anti-Sideways Filter
  * VWAP (Volume Weighted Average Price)
  * MACD (12, 26, 9) Momentum & Histogram
  * Relative Volume (RVOL >= 1.15x vs Volume SMA 20)
- Cooldown Anti-Spam per pair (default 5 bars)
- Exact Pine v3.1 Split Entry (50% / 50%) via Dynamic ATR(14):
  * Entry 1 = 0.25x ATR, Entry 2 = 1.50x ATR
  * SL = max/min(Swing ± 0.2x ATR, AvgEntry ± 1.50x ATR) with min risk 0.8x ATR
  * TP 1 = 1.20 R:R (50%), TP 2 = 2.20 R:R (50%), Auto BEP after TP 1
- OKX Futures 10x Leverage Position Sizing, Fee & Net Profit Estimator ($2 target check)
- Liquidation distance warning + Minimum ATR% volatility filter
- Zero external dependencies (Python Standard Library only)
"""

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import csv
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

OKX_BASE_URL = "https://www.okx.com"
BYBIT_BASE_URLS = ("https://api.bybit.com", "https://api.bytick.com")
BINANCE_FAPI_BASE_URL = "https://fapi.binance.com"
EXCHANGE_LABELS = {"bybit": "Bybit", "okx": "OKX", "binance": "Binance"}
WIB = timezone(timedelta(hours=7))

# Ticker non-kripto (TradFi, komoditas, indeks saham, forex) yang ikut terdaftar di
# Bybit/Binance tapi bukan aset kripto murni. Dicocokkan persis pada base symbol agar
# koin kripto dengan nama mirip (mis. XAUT, EURT) tidak ikut terbuang.
NON_CRYPTO_BASE_TICKERS = {
    "XAU", "XAG", "XPT", "XPD",
    "SOXL", "NVDA", "TSLA", "AAPL", "MSFT", "AMZN", "GOOGL", "META",
    "NFLX", "COIN", "MSTR", "AMD", "INTC", "AVGO",
    "SPY", "QQQ", "NAS100", "US30", "US500", "US2000", "DJI", "VIX",
    "EUR", "GBP", "JPY", "AUD", "CHF", "CAD", "NZD", "CNH",
}

BYBIT_INTERVAL_MAP = {
    "1m": "1",
    "3m": "3",
    "5m": "5",
    "15m": "15",
    "30m": "30",
    "1H": "60",
    "2H": "120",
    "4H": "240",
    "6H": "360",
    "12H": "720",
    "1D": "D",
}

BINANCE_INTERVAL_MAP = {
    "1m": "1m",
    "3m": "3m",
    "5m": "5m",
    "15m": "15m",
    "30m": "30m",
    "1H": "1h",
    "2H": "2h",
    "4H": "4h",
    "6H": "6h",
    "12H": "12h",
    "1D": "1d",
}

BAR_TO_MS = {
    "1m": 60_000,
    "3m": 180_000,
    "5m": 300_000,
    "15m": 900_000,
    "30m": 1_800_000,
    "1H": 3_600_000,
    "2H": 7_200_000,
    "4H": 14_400_000,
    "6H": 21_600_000,
    "12H": 43_200_000,
    "1D": 86_400_000,
}

TF_ALIASES = {
    "1": "1m", "3": "3m", "5": "5m", "15": "15m", "30": "30m",
    "60": "1H", "120": "2H", "240": "4H", "360": "6H", "720": "12H",
    "1h": "1H", "2h": "2H", "4h": "4H", "6h": "6H", "12h": "12H",
    "1d": "1D", "d": "1D",
}


def load_env(path: str = ".env") -> None:
    """Minimal .env loader (no external dependencies)."""
    if not os.path.exists(path):
        return
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            os.environ.setdefault(key.strip(), val.strip().strip('"').strip("'"))


def normalize_bar(bar: str) -> str:
    """Normalizes timeframe input (including Pine minutes like '60') to OKX bar format."""
    b = bar.strip()
    if b in BAR_TO_MS:
        return b
    return TF_ALIASES.get(b, TF_ALIASES.get(b.lower(), b))


_API_RATE_LOCK = threading.Lock()
_LAST_API_CALL = 0.0
_MIN_API_INTERVAL = 0.11  # ~9 req/sec, aman di bawah limit publik OKX (20 req/2s)


def fetch_json(url: str, timeout: int = 12, retries: int = 2) -> dict | list:
    global _LAST_API_CALL
    for attempt in range(retries + 1):
        with _API_RATE_LOCK:
            now = time.monotonic()
            wait = _MIN_API_INTERVAL - (now - _LAST_API_CALL)
            if wait > 0:
                time.sleep(wait)
            _LAST_API_CALL = time.monotonic()

        req = urllib.request.Request(
            url,
            headers={"User-Agent": "Mozilla/5.0 (compatible; multi-exchange-signal-bot/3.4)"},
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < retries:
                time.sleep(1.5 * (attempt + 1))
                continue
            raise
    return {}


_BYBIT_BASE_IDX = 0


def fetch_bybit_json(path: str, timeout: int = 12) -> dict:
    """Fetch Bybit V5 JSON with automatic fallback to api.bytick.com."""
    global _BYBIT_BASE_IDX
    order = (
        (BYBIT_BASE_URLS[0], BYBIT_BASE_URLS[1])
        if _BYBIT_BASE_IDX == 0
        else (BYBIT_BASE_URLS[1], BYBIT_BASE_URLS[0])
    )
    last_err: Exception | None = None
    for idx, base in enumerate(order):
        try:
            data = fetch_json(f"{base}{path}", timeout=timeout)
            if not isinstance(data, dict) or data.get("retCode") != 0:
                msg = data.get("retMsg") if isinstance(data, dict) else "invalid response"
                raise RuntimeError(f"Bybit API error: {msg}")
            _BYBIT_BASE_IDX = 0 if base == BYBIT_BASE_URLS[0] else 1
            return data
        except Exception as e:
            last_err = e
            if idx == 0:
                continue
    raise last_err or RuntimeError("Bybit API unreachable")


def is_perp_symbol(inst_id: str, exchange: str = "bybit") -> bool:
    if exchange in ("bybit", "binance"):
        return True
    return inst_id.endswith("-SWAP")


def normalize_inst_id(symbol: str, default_type: str = "SWAP", exchange: str = "bybit") -> str:
    """
    Normalizes user input symbol for the target exchange.
    OKX: 'SOL' -> 'SOL-USDT-SWAP' (or 'SOL-USDT' for SPOT).
    Bybit/Binance: 'SOL' / 'SOL-USDT-SWAP' -> 'SOLUSDT'.
    """
    s = symbol.strip().upper()
    if exchange == "okx":
        if s.endswith("-SWAP") or "-USDT-" in s or "-USD-" in s:
            return s
        if "-" in s:
            return s
        if s.endswith("USDT"):
            base = s[:-4]
            return f"{base}-USDT-SWAP" if default_type == "SWAP" else f"{base}-USDT"
        return f"{s}-USDT-SWAP" if default_type == "SWAP" else f"{s}-USDT"

    cleaned = s.replace("-SWAP", "").replace("-", "")
    if cleaned.endswith("USDT") and len(cleaned) > 4:
        return cleaned
    return f"{cleaned}USDT"


def base_ticker(inst_id: str) -> str:
    """Base symbol tanpa quote currency: BTCUSDT -> BTC, BTC-USDT-SWAP -> BTC."""
    s = inst_id.strip().upper().replace("-SWAP", "")
    if "-" in s:
        return s.split("-")[0]
    for quote in ("USDT", "USDC", "USD", "BTC", "ETH"):
        if s.endswith(quote) and len(s) > len(quote):
            return s[: -len(quote)]
    return s


def is_non_crypto_pair(inst_id: str) -> bool:
    return base_ticker(inst_id) in NON_CRYPTO_BASE_TICKERS


def fetch_top_volume_pairs(
    limit: int = 0,
    inst_type: str = "SWAP",
    quote: str = "USDT",
    min_vol_usd: float = 0.0,
    exchange: str = "bybit",
) -> list[str]:
    """
    Fetch active pairs from Bybit, OKX, or Binance sorted by 24h USD volume.
    limit <= 0 returns all matching pairs without coin limit.
    """
    quote_upper = quote.strip().upper()
    all_tickers: list[tuple[float, str]] = []
    ex_label = EXCHANGE_LABELS.get(exchange, exchange.upper())

    try:
        if exchange == "bybit":
            payload = fetch_bybit_json("/v5/market/tickers?category=linear")
            items = payload.get("result", {}).get("list", [])
            for t in items:
                sym = t.get("symbol", "")
                if not sym or "-" in sym:
                    continue
                if is_non_crypto_pair(sym):
                    continue
                if quote_upper != "ALL" and not sym.endswith(quote_upper):
                    continue
                vol_usd = float(t.get("turnover24h", 0) or 0)
                last_px = float(t.get("lastPrice", 0) or 0)
                if vol_usd <= 0 or last_px <= 0:
                    continue
                if min_vol_usd > 0 and vol_usd < min_vol_usd:
                    continue
                all_tickers.append((vol_usd, sym))
        elif exchange == "binance":
            data = fetch_json(f"{BINANCE_FAPI_BASE_URL}/fapi/v1/ticker/24hr")
            if not isinstance(data, list):
                raise RuntimeError("Invalid Binance ticker payload")
            for t in data:
                sym = t.get("symbol", "")
                if not sym or "_" in sym:
                    continue
                if is_non_crypto_pair(sym):
                    continue
                if quote_upper != "ALL" and not sym.endswith(quote_upper):
                    continue
                vol_usd = float(t.get("quoteVolume", 0) or 0)
                last_px = float(t.get("lastPrice", 0) or 0)
                if vol_usd <= 0 or last_px <= 0:
                    continue
                if min_vol_usd > 0 and vol_usd < min_vol_usd:
                    continue
                all_tickers.append((vol_usd, sym))
        else:
            types_to_fetch = ["SWAP", "SPOT"] if inst_type.upper() == "ALL" else [inst_type.upper()]
            for itype in types_to_fetch:
                url = f"{OKX_BASE_URL}/api/v5/market/tickers?instType={itype}"
                payload = fetch_json(url)
                data = payload.get("data", []) if isinstance(payload, dict) else []
                for t in data:
                    inst_id = t.get("instId", "")
                    if is_non_crypto_pair(inst_id):
                        continue
                    vol_ccy = float(t.get("volCcy24h", 0) or 0)
                    last_px = float(t.get("last", 0) or 0)
                    if vol_ccy <= 0 or last_px <= 0:
                        continue
                    if quote_upper != "ALL" and f"-{quote_upper}" not in inst_id:
                        continue
                    est_vol_usd = (vol_ccy * last_px) if inst_id.endswith("-SWAP") else vol_ccy
                    if min_vol_usd > 0 and est_vol_usd < min_vol_usd:
                        continue
                    all_tickers.append((est_vol_usd, inst_id))

        all_tickers.sort(key=lambda item: item[0], reverse=True)
        seen: set[str] = set()
        result: list[str] = []
        for _, iid in all_tickers:
            if iid not in seen:
                seen.add(iid)
                result.append(iid)
        return result[:limit] if limit > 0 else result
    except Exception as e:
        print(f"[WARN] Gagal mengambil daftar pair {ex_label}: {e}")
        if exchange == "okx":
            if inst_type.upper() == "SPOT":
                return ["BTC-USDT", "ETH-USDT", "SOL-USDT", "DOGE-USDT", "PEPE-USDT"]
            return ["BTC-USDT-SWAP", "ETH-USDT-SWAP", "SOL-USDT-SWAP", "DOGE-USDT-SWAP", "PEPE-USDT-SWAP"]
        return ["BTCUSDT", "ETHUSDT", "SOLUSDT", "DOGEUSDT", "XRPUSDT"]


def fetch_latest_prices_map(inst_types: list[str], exchange: str = "bybit") -> dict[str, float]:
    """Batch-fetch latest prices for active signal tracking (minimizes API calls)."""
    prices: dict[str, float] = {}
    if exchange == "bybit":
        try:
            payload = fetch_bybit_json("/v5/market/tickers?category=linear")
            for t in payload.get("result", {}).get("list", []):
                sym = t.get("symbol", "")
                last_px = float(t.get("lastPrice", 0) or 0)
                if sym and last_px > 0:
                    prices[sym] = last_px
        except Exception:
            pass
        return prices

    if exchange == "binance":
        try:
            data = fetch_json(f"{BINANCE_FAPI_BASE_URL}/fapi/v1/ticker/24hr")
            if isinstance(data, list):
                for t in data:
                    sym = t.get("symbol", "")
                    last_px = float(t.get("lastPrice", 0) or 0)
                    if sym and last_px > 0:
                        prices[sym] = last_px
        except Exception:
            pass
        return prices

    for itype in inst_types:
        try:
            url = f"{OKX_BASE_URL}/api/v5/market/tickers?instType={itype}"
            payload = fetch_json(url)
            for t in (payload.get("data", []) if isinstance(payload, dict) else []):
                iid = t.get("instId", "")
                last_px = float(t.get("last", 0) or 0)
                if iid and last_px > 0:
                    prices[iid] = last_px
        except Exception:
            continue
    return prices


def fetch_derivatives_info(inst_id: str, exchange: str = "bybit") -> dict[str, float | None]:
    """Fetch public Funding Rate (%) and Open Interest (USD) for perpetual pairs."""
    info: dict[str, float | None] = {"funding_pct": None, "oi_usd": None}
    if not is_perp_symbol(inst_id, exchange):
        return info
    if exchange == "bybit":
        try:
            q = urllib.parse.urlencode({"category": "linear", "symbol": inst_id})
            items = fetch_bybit_json(f"/v5/market/tickers?{q}").get("result", {}).get("list", [])
            if items:
                fr = items[0].get("fundingRate")
                oi_val = items[0].get("openInterestValue")
                if fr not in (None, ""):
                    info["funding_pct"] = float(fr) * 100.0
                if oi_val not in (None, ""):
                    info["oi_usd"] = float(oi_val)
        except Exception:
            pass
        return info

    if exchange == "binance":
        try:
            q = urllib.parse.urlencode({"symbol": inst_id})
            prem = fetch_json(f"{BINANCE_FAPI_BASE_URL}/fapi/v1/premiumIndex?{q}")
            if isinstance(prem, dict) and prem.get("lastFundingRate") not in (None, ""):
                info["funding_pct"] = float(prem["lastFundingRate"]) * 100.0
        except Exception:
            pass
        return info

    try:
        q = urllib.parse.urlencode({"instId": inst_id})
        payload = fetch_json(f"{OKX_BASE_URL}/api/v5/public/funding-rate?{q}")
        fr_data = payload.get("data", []) if isinstance(payload, dict) else []
        if fr_data:
            info["funding_pct"] = float(fr_data[0].get("fundingRate", 0) or 0) * 100.0
    except Exception:
        pass
    try:
        q = urllib.parse.urlencode({"instType": "SWAP", "instId": inst_id})
        payload = fetch_json(f"{OKX_BASE_URL}/api/v5/public/open-interest?{q}")
        oi_data = payload.get("data", []) if isinstance(payload, dict) else []
        if oi_data:
            info["oi_usd"] = float(oi_data[0].get("oiUsd", 0) or 0)
    except Exception:
        pass
    return info


def fetch_candles_history(
    inst_id: str,
    bar: str = "15m",
    total_limit: int = 500,
    exchange: str = "bybit",
) -> list[dict]:
    """Fetch >300 historical closed candles via pagination (for --backtest)."""
    norm_bar = normalize_bar(bar)
    bar_ms = BAR_TO_MS.get(norm_bar, 900_000)
    now_ms = int(time.time() * 1000)
    collected: list[dict] = []
    end_ts: int | None = None

    while len(collected) < total_limit:
        if exchange == "bybit":
            batch_limit = min(300, total_limit - len(collected))
            query = {
                "category": "linear",
                "symbol": inst_id,
                "interval": BYBIT_INTERVAL_MAP.get(norm_bar, "15"),
                "limit": batch_limit,
            }
            if end_ts is not None:
                query["end"] = str(end_ts)
            payload = fetch_bybit_json(f"/v5/market/kline?{urllib.parse.urlencode(query)}")
            raw = payload.get("result", {}).get("list", [])
            if not raw:
                break
            for row in raw:
                ts = int(row[0])
                collected.append({
                    "ts": ts,
                    "open": float(row[1]),
                    "high": float(row[2]),
                    "low": float(row[3]),
                    "close": float(row[4]),
                    "vol": float(row[5]),
                    "confirm": (ts + bar_ms) <= now_ms,
                })
            oldest_ts = int(raw[-1][0])
            if end_ts == oldest_ts - 1 or len(raw) < batch_limit:
                break
            end_ts = oldest_ts - 1
        elif exchange == "binance":
            batch_limit = min(500, total_limit - len(collected))
            query = {
                "symbol": inst_id,
                "interval": BINANCE_INTERVAL_MAP.get(norm_bar, "15m"),
                "limit": batch_limit,
            }
            if end_ts is not None:
                query["endTime"] = str(end_ts)
            raw = fetch_json(f"{BINANCE_FAPI_BASE_URL}/fapi/v1/klines?{urllib.parse.urlencode(query)}")
            if not isinstance(raw, list) or not raw:
                break
            for row in raw:
                ts = int(row[0])
                close_ts = int(row[6])
                collected.append({
                    "ts": ts,
                    "open": float(row[1]),
                    "high": float(row[2]),
                    "low": float(row[3]),
                    "close": float(row[4]),
                    "vol": float(row[5]),
                    "confirm": close_ts <= now_ms,
                })
            oldest_ts = int(raw[0][0])
            if end_ts == oldest_ts - 1 or len(raw) < batch_limit:
                break
            end_ts = oldest_ts - 1
        else:
            batch_limit = min(300, total_limit - len(collected))
            query = {"instId": inst_id, "bar": norm_bar, "limit": batch_limit}
            if end_ts is not None:
                query["after"] = str(end_ts)
            url = f"{OKX_BASE_URL}/api/v5/market/candles?{urllib.parse.urlencode(query)}"
            payload = fetch_json(url)
            if not isinstance(payload, dict) or payload.get("code") != "0":
                msg = payload.get("msg") if isinstance(payload, dict) else "invalid response"
                raise RuntimeError(f"OKX API error for {inst_id} ({norm_bar}): {msg}")
            raw = payload.get("data", [])
            if not raw:
                break
            for row in raw:
                collected.append({
                    "ts": int(row[0]),
                    "open": float(row[1]),
                    "high": float(row[2]),
                    "low": float(row[3]),
                    "close": float(row[4]),
                    "vol": float(row[5]),
                    "confirm": row[8] == "1",
                })
            oldest_ts = int(raw[-1][0])
            if end_ts == oldest_ts or len(raw) < batch_limit:
                break
            end_ts = oldest_ts

    # Deduplicate by timestamp and sort oldest -> newest
    by_ts = {c["ts"]: c for c in collected}
    ordered = [by_ts[ts] for ts in sorted(by_ts.keys())]
    confirmed = [c for c in ordered if c["confirm"]]
    return confirmed if len(confirmed) >= 40 else ordered[:-1]


def fetch_candles(
    inst_id: str,
    bar: str = "15m",
    limit: int = 300,
    exchange: str = "bybit",
) -> list[dict]:
    """Fetch closed candles from Bybit, OKX, or Binance (max 300), ordered oldest -> newest."""
    norm_bar = normalize_bar(bar)
    bar_ms = BAR_TO_MS.get(norm_bar, 900_000)
    now_ms = int(time.time() * 1000)

    if exchange == "bybit":
        params = urllib.parse.urlencode({
            "category": "linear",
            "symbol": inst_id,
            "interval": BYBIT_INTERVAL_MAP.get(norm_bar, "15"),
            "limit": min(limit, 300),
        })
        payload = fetch_bybit_json(f"/v5/market/kline?{params}")
        raw = payload.get("result", {}).get("list", [])
        candles = [
            {
                "ts": int(row[0]),
                "open": float(row[1]),
                "high": float(row[2]),
                "low": float(row[3]),
                "close": float(row[4]),
                "vol": float(row[5]),
                "confirm": (int(row[0]) + bar_ms) <= now_ms,
            }
            for row in raw
        ]
        # Bybit returns newest first; reverse to oldest -> newest.
        candles.reverse()
        confirmed = [c for c in candles if c["confirm"]]
        return confirmed if len(confirmed) >= 40 else candles[:-1]

    if exchange == "binance":
        params = urllib.parse.urlencode({
            "symbol": inst_id,
            "interval": BINANCE_INTERVAL_MAP.get(norm_bar, "15m"),
            "limit": min(limit, 300),
        })
        raw = fetch_json(f"{BINANCE_FAPI_BASE_URL}/fapi/v1/klines?{params}")
        if not isinstance(raw, list):
            raise RuntimeError(f"Binance API error for {inst_id} ({norm_bar}): invalid response")
        # Binance klines are already ordered oldest -> newest.
        candles = [
            {
                "ts": int(row[0]),
                "open": float(row[1]),
                "high": float(row[2]),
                "low": float(row[3]),
                "close": float(row[4]),
                "vol": float(row[5]),
                "confirm": int(row[6]) <= now_ms,
            }
            for row in raw
        ]
        confirmed = [c for c in candles if c["confirm"]]
        return confirmed if len(confirmed) >= 40 else candles[:-1]

    params = urllib.parse.urlencode({"instId": inst_id, "bar": norm_bar, "limit": min(limit, 300)})
    url = f"{OKX_BASE_URL}/api/v5/market/candles?{params}"
    payload = fetch_json(url)
    if not isinstance(payload, dict) or payload.get("code") != "0":
        msg = payload.get("msg") if isinstance(payload, dict) else "invalid response"
        raise RuntimeError(f"OKX API error for {inst_id} ({norm_bar}): {msg}")

    raw = payload.get("data", [])
    candles = [
        {
            "ts": int(row[0]),
            "open": float(row[1]),
            "high": float(row[2]),
            "low": float(row[3]),
            "close": float(row[4]),
            "vol": float(row[5]),
            "confirm": row[8] == "1",
        }
        for row in raw
    ]
    candles.reverse()
    confirmed = [c for c in candles if c["confirm"]]
    return confirmed if len(confirmed) >= 40 else candles[:-1]


def calc_sma(values: list[float], period: int) -> list[float | None]:
    out: list[float | None] = [None] * len(values)
    if len(values) < period:
        return out
    current_sum = sum(values[:period])
    out[period - 1] = current_sum / period
    for i in range(period, len(values)):
        current_sum += values[i] - values[i - period]
        out[i] = current_sum / period
    return out


def calc_ema(values: list[float], period: int) -> list[float | None]:
    out: list[float | None] = [None] * len(values)
    if len(values) < period:
        return out
    k = 2.0 / (period + 1)
    sma = sum(values[:period]) / period
    out[period - 1] = sma
    curr_ema = sma
    for i in range(period, len(values)):
        curr_ema = values[i] * k + curr_ema * (1.0 - k)
        out[i] = curr_ema
    return out


def calc_rsi(values: list[float], period: int = 14) -> list[float | None]:
    out: list[float | None] = [None] * len(values)
    if period <= 0 or len(values) <= period:
        return out
    gains, losses = 0.0, 0.0
    for i in range(1, period + 1):
        diff = values[i] - values[i - 1]
        if diff >= 0:
            gains += diff
        else:
            losses -= diff

    avg_gain = gains / period
    avg_loss = losses / period
    out[period] = 100.0 if avg_loss == 0 else 100.0 - (100.0 / (1.0 + avg_gain / avg_loss))

    for i in range(period + 1, len(values)):
        diff = values[i] - values[i - 1]
        gain = diff if diff > 0 else 0.0
        loss = -diff if diff < 0 else 0.0
        avg_gain = (avg_gain * (period - 1) + gain) / period
        avg_loss = (avg_loss * (period - 1) + loss) / period
        out[i] = 100.0 if avg_loss == 0 else 100.0 - (100.0 / (1.0 + avg_gain / avg_loss))
    return out


def calc_atr(candles: list[dict], period: int = 14) -> list[float | None]:
    """Average True Range (Wilder's smoothing)."""
    out: list[float | None] = [None] * len(candles)
    if len(candles) <= period:
        return out

    tr_list = [candles[0]["high"] - candles[0]["low"]]
    for i in range(1, len(candles)):
        h = candles[i]["high"]
        l = candles[i]["low"]
        pc = candles[i - 1]["close"]
        tr = max(h - l, abs(h - pc), abs(l - pc))
        tr_list.append(tr)

    atr = sum(tr_list[:period]) / period
    out[period - 1] = atr
    for i in range(period, len(candles)):
        atr = (atr * (period - 1) + tr_list[i]) / period
        out[i] = atr
    return out


def calc_dmi_adx(candles: list[dict], period: int = 14) -> tuple[list[float | None], list[float | None], list[float | None]]:
    """Calculates +DI, -DI, and ADX."""
    n = len(candles)
    di_plus_out: list[float | None] = [None] * n
    di_minus_out: list[float | None] = [None] * n
    adx_out: list[float | None] = [None] * n

    if n <= period * 2:
        return di_plus_out, di_minus_out, adx_out

    tr_list = []
    dm_plus_list = []
    dm_minus_list = []

    for i in range(1, n):
        h = candles[i]["high"]
        l = candles[i]["low"]
        ph = candles[i - 1]["high"]
        pl = candles[i - 1]["low"]
        pc = candles[i - 1]["close"]

        tr = max(h - l, abs(h - pc), abs(l - pc))
        tr_list.append(tr)

        up_move = h - ph
        down_move = pl - l

        dm_plus_list.append(up_move if (up_move > down_move and up_move > 0) else 0.0)
        dm_minus_list.append(down_move if (down_move > up_move and down_move > 0) else 0.0)

    smooth_tr = sum(tr_list[:period])
    smooth_dm_plus = sum(dm_plus_list[:period])
    smooth_dm_minus = sum(dm_minus_list[:period])

    dx_list = []
    for i in range(period, len(tr_list)):
        smooth_tr = smooth_tr - (smooth_tr / period) + tr_list[i]
        smooth_dm_plus = smooth_dm_plus - (smooth_dm_plus / period) + dm_plus_list[i]
        smooth_dm_minus = smooth_dm_minus - (smooth_dm_minus / period) + dm_minus_list[i]

        di_plus = (100.0 * smooth_dm_plus / smooth_tr) if smooth_tr > 0 else 0.0
        di_minus = (100.0 * smooth_dm_minus / smooth_tr) if smooth_tr > 0 else 0.0
        candle_idx = i + 1
        di_plus_out[candle_idx] = di_plus
        di_minus_out[candle_idx] = di_minus

        di_sum = di_plus + di_minus
        dx = (100.0 * abs(di_plus - di_minus) / di_sum) if di_sum > 0 else 0.0
        dx_list.append((candle_idx, dx))

    if len(dx_list) >= period:
        adx = sum(x[1] for x in dx_list[:period]) / period
        adx_out[dx_list[period - 1][0]] = adx
        for i in range(period, len(dx_list)):
            c_idx, curr_dx = dx_list[i]
            adx = (adx * (period - 1) + curr_dx) / period
            adx_out[c_idx] = adx

    return di_plus_out, di_minus_out, adx_out


def calc_macd(values: list[float], fast: int = 12, slow: int = 26, signal: int = 9) -> tuple[list[float | None], list[float | None], list[float | None]]:
    """Calculates MACD line, Signal line, and Histogram."""
    ema_fast = calc_ema(values, fast)
    ema_slow = calc_ema(values, slow)

    macd_line: list[float | None] = [None] * len(values)
    valid_macd_indices = []
    valid_macd_vals = []
    for i in range(len(values)):
        if ema_fast[i] is not None and ema_slow[i] is not None:
            m = ema_fast[i] - ema_slow[i]  # type: ignore[operator]
            macd_line[i] = m
            valid_macd_indices.append(i)
            valid_macd_vals.append(m)

    signal_line: list[float | None] = [None] * len(values)
    hist: list[float | None] = [None] * len(values)

    if len(valid_macd_vals) >= signal:
        sig_ema = calc_ema(valid_macd_vals, signal)
        for idx, s_val in enumerate(sig_ema):
            real_idx = valid_macd_indices[idx]
            signal_line[real_idx] = s_val
            if s_val is not None and macd_line[real_idx] is not None:
                hist[real_idx] = macd_line[real_idx] - s_val  # type: ignore[operator]

    return macd_line, signal_line, hist


def calc_vwap(candles: list[dict], lookback: int = 50) -> float:
    """Calculates UTC daily session VWAP matching TradingView / index.html."""
    if not candles:
        return 0.0
    cum_pv = 0.0
    cum_vol = 0.0
    last_day = -1
    last_val = candles[-1]["close"]
    for c in candles:
        day = int(c["ts"] // 86400000)
        if day != last_day:
            last_day = day
            cum_pv = 0.0
            cum_vol = 0.0
        hlc3 = (c["high"] + c["low"] + c["close"]) / 3.0
        vol = max(c["vol"], 0.00001)
        cum_pv += hlc3 * vol
        cum_vol += vol
        last_val = cum_pv / cum_vol if cum_vol > 0 else c["close"]
    return last_val


def fmt_price(p: float) -> str:
    """Smart price formatting for micro-caps (PEPE) up to high-value assets (BTC)."""
    if p >= 1000:
        return f"{p:,.2f}"
    if p >= 1:
        return f"{p:,.4f}"
    if p >= 0.01:
        return f"{p:,.5f}"
    if p >= 0.0001:
        return f"{p:,.6f}"
    return f"{p:,.8f}"


def calc_position_metrics(
    avg_entry: float,
    tp1: float,
    tp2: float,
    sl: float,
    balance_usdt: float,
    alloc_pct: float,
    leverage: float,
    fee_rt_pct: float,
) -> dict:
    """Calculates margin, notional, round-trip fees, and net PnL in USDT."""
    total_margin = balance_usdt * (alloc_pct / 100.0)
    entry_margin_each = total_margin / 2.0
    notional_total = total_margin * leverage
    entry_notional_each = notional_total / 2.0

    tp1_move = abs(tp1 - avg_entry) / avg_entry if avg_entry > 0 else 0.0
    tp2_move = abs(tp2 - avg_entry) / avg_entry if avg_entry > 0 else 0.0
    sl_move = abs(sl - avg_entry) / avg_entry if avg_entry > 0 else 0.0

    fee_total = notional_total * (fee_rt_pct / 100.0)
    tp1_net = (notional_total * 0.5) * tp1_move - (fee_total * 0.5)
    tp2_net = (notional_total * 0.5) * tp2_move - (fee_total * 0.5)
    total_tp_net = tp1_net + tp2_net
    tp1_bep_net = tp1_net - (fee_total * 0.5)
    sl_net_loss = notional_total * sl_move + fee_total

    liq_dist_pct = (95.0 / leverage) if leverage > 1.0 else 100.0

    return {
        "total_margin": total_margin,
        "entry_margin_each": entry_margin_each,
        "notional_total": notional_total,
        "entry_notional_each": entry_notional_each,
        "fee_total": fee_total,
        "tp1_pct": tp1_move * 100.0,
        "tp2_pct": tp2_move * 100.0,
        "sl_pct": sl_move * 100.0,
        "tp1_net": tp1_net,
        "tp2_net": tp2_net,
        "total_tp_net": total_tp_net,
        "tp1_bep_net": tp1_bep_net,
        "sl_net_loss": sl_net_loss,
        "liq_dist_pct": liq_dist_pct,
    }


def send_telegram(token: str, chat_id: str, text: str) -> None:
    if not token or not chat_id:
        return
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = urllib.parse.urlencode({"chat_id": chat_id, "text": text, "parse_mode": "HTML"}).encode("utf-8")
    req = urllib.request.Request(url, data=payload, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            resp.read()
    except urllib.error.URLError as e:
        print(f"[WARN] Gagal kirim Telegram: {e}")


def send_discord(webhook_url: str, title: str, description: str, color: int = 3447003) -> None:
    if not webhook_url:
        return
    clean_desc = (
        description.replace("<b>", "**")
        .replace("</b>", "**")
        .replace("<i>", "*")
        .replace("</i>", "*")
    )
    body = json.dumps({
        "username": "OKX Signal ULTRA",
        "embeds": [{"title": title, "description": clean_desc[:4000], "color": color}],
    }).encode("utf-8")
    req = urllib.request.Request(
        webhook_url,
        data=body,
        headers={
            "Content-Type": "application/json",
            "User-Agent": "Mozilla/5.0 (compatible; okx-signal-bot/3.3)",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            resp.read()
    except Exception as e:
        print(f"[WARN] Gagal kirim Discord Webhook: {e}")


def send_custom_webhook(webhook_url: str, payload: dict) -> None:
    if not webhook_url:
        return
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        webhook_url,
        data=body,
        headers={
            "Content-Type": "application/json",
            "User-Agent": "Mozilla/5.0 (compatible; okx-signal-bot/3.3)",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            resp.read()
    except Exception as e:
        print(f"[WARN] Gagal kirim Custom Webhook: {e}")


def load_bot_state(state_file: str) -> dict:
    today_wib = datetime.now(WIB).strftime("%Y-%m-%d")
    default_state = {
        "last_alerted": {},
        "last_alert_time": {},
        "active_signals": [],
        "daily_sl": {"date": today_wib, "count": 0},
    }
    if not state_file or not os.path.exists(state_file):
        return default_state
    try:
        with open(state_file, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return default_state
        data.setdefault("last_alerted", {})
        data.setdefault("last_alert_time", {})
        data.setdefault("active_signals", [])
        ds = data.setdefault("daily_sl", {"date": today_wib, "count": 0})
        if ds.get("date") != today_wib:
            data["daily_sl"] = {"date": today_wib, "count": 0}
        return data
    except Exception as e:
        print(f"[WARN] Gagal memuat state {state_file}: {e}")
        return default_state


_STATE_SAVE_LOCK = threading.Lock()
_LAST_SAVED_STATE: dict[str, str] = {}
_CSV_LOCK = threading.Lock()
CSV_MAX_BYTES = 10 * 1024 * 1024
ALERT_TTL_SEC = 86400.0
SIGNAL_MAX_AGE_HOURS = 72.0


def save_bot_state(state_file: str, state: dict) -> None:
    if not state_file:
        return
    try:
        payload = json.dumps(state, indent=2, sort_keys=True)
    except Exception as e:
        print(f"[WARN] Gagal serialisasi state {state_file}: {e}")
        return

    with _STATE_SAVE_LOCK:
        if _LAST_SAVED_STATE.get(state_file) == payload:
            return
        parent_dir = os.path.dirname(os.path.abspath(state_file))
        if parent_dir:
            os.makedirs(parent_dir, exist_ok=True)
        tmp_path = f"{state_file}.{os.getpid()}.{threading.get_ident()}.tmp"
        try:
            with open(tmp_path, "w", encoding="utf-8") as f:
                f.write(payload)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_path, state_file)
            _LAST_SAVED_STATE[state_file] = payload
        except Exception as e:
            print(f"[WARN] Gagal menyimpan state {state_file}: {e}")
            try:
                if os.path.exists(tmp_path):
                    os.remove(tmp_path)
            except OSError:
                pass


def append_signal_csv(csv_path: str, row: dict) -> None:
    if not csv_path:
        return
    fieldnames = [
        "timestamp_wib", "event", "inst_id", "timeframe", "direction",
        "score", "price", "entry1", "entry2", "avg_entry", "sl", "tp1", "tp2", "note",
    ]
    with _CSV_LOCK:
        try:
            if os.path.exists(csv_path) and os.path.getsize(csv_path) >= CSV_MAX_BYTES:
                os.replace(csv_path, f"{csv_path}.bak")
            file_exists = os.path.exists(csv_path) and os.path.getsize(csv_path) > 0
            with open(csv_path, "a", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=fieldnames)
                if not file_exists:
                    writer.writeheader()
                writer.writerow({k: row.get(k, "") for k in fieldnames})
        except Exception as e:
            print(f"[WARN] Gagal menulis log CSV {csv_path}: {e}")


def process_active_signals(
    state: dict,
    prices_map: dict[str, float],
    tg_token: str,
    tg_chat_id: str,
    discord_url: str,
    custom_webhook_url: str,
    csv_path: str,
    max_age_hours: float = SIGNAL_MAX_AGE_HOURS,
) -> bool:
    """
    Checks open tracked signals against latest market prices for TP1->BEP, TP2, SL, or EXPIRED hits.
    Returns True if state changed.
    """
    active = state.get("active_signals", [])
    if not active:
        return False

    today_wib = datetime.now(WIB).strftime("%Y-%m-%d")
    if state.get("daily_sl", {}).get("date") != today_wib:
        state["daily_sl"] = {"date": today_wib, "count": 0}

    now_epoch_ms = time.time() * 1000.0
    max_age_ms = max(max_age_hours, 0.0) * 3600.0 * 1000.0
    now_wib = datetime.now(WIB).strftime("%Y-%m-%d %H:%M:%S WIB")
    remaining: list[dict] = []
    changed = False

    for sig in active:
        iid = sig["inst_id"]
        px = prices_map.get(iid) if prices_map else None
        opened_ts = sig.get("opened_ts")
        if opened_ts is None:
            sig["opened_ts"] = int(now_epoch_ms)
            opened_ts = sig["opened_ts"]
            changed = True
        is_expired = max_age_ms > 0 and (now_epoch_ms - float(opened_ts)) >= max_age_ms

        if not px and not is_expired:
            remaining.append(sig)
            continue

        direction = sig["direction"]
        status = sig.get("status", "OPEN")
        avg_e = float(sig["avg_entry"])
        sl = float(sig["sl"])
        tp1 = float(sig["tp1"])
        tp2 = float(sig["tp2"])
        event: str | None = None
        note = ""

        if px:
            if direction == "LONG":
                if status == "OPEN":
                    if px <= sl:
                        event = "SL_HIT"
                    elif px >= tp2:
                        event = "TP2_HIT"
                    elif px >= tp1:
                        event = "TP1_BEP"
                elif status == "TP1_BEP":
                    if px >= tp2:
                        event = "TP2_HIT"
                    elif px <= avg_e:
                        event = "BEP_HIT"
            else:  # SHORT
                if status == "OPEN":
                    if px >= sl:
                        event = "SL_HIT"
                    elif px <= tp2:
                        event = "TP2_HIT"
                    elif px <= tp1:
                        event = "TP1_BEP"
                elif status == "TP1_BEP":
                    if px <= tp2:
                        event = "TP2_HIT"
                    elif px >= avg_e:
                        event = "BEP_HIT"

        if not event and is_expired:
            event = "EXPIRED"
            if not px:
                px = float(sig.get("price") or avg_e)

        if not event:
            remaining.append(sig)
            continue

        changed = True
        if event == "TP1_BEP":
            sig["status"] = "TP1_BEP"
            sig["sl"] = avg_e
            remaining.append(sig)
            title = f"✅ TP 1 HIT — {iid} ({sig['direction']})"
            msg = (
                f"<b>✅ TP 1 HIT — {iid} ({sig['bar']})</b>\n"
                f"Arah: <b>{direction}</b> | Harga: <b>{fmt_price(px)}</b>\n"
                f"🛡️ <b>Auto BEP Aktif:</b> Geser SL ke Avg Entry <b>{fmt_price(avg_e)}</b>!\n"
                f"Target berikutnya TP 2: <b>{fmt_price(tp2)}</b>\n"
                f"<i>{now_wib}</i>"
            )
            color = 3066993
            note = f"SL digeser ke BEP {fmt_price(avg_e)}"
        elif event == "TP2_HIT":
            title = f"🎯 TP 2 FULL HIT — {iid} ({sig['direction']})"
            msg = (
                f"<b>🎯 TP 2 FULL HIT — {iid} ({sig['bar']})</b>\n"
                f"Arah: <b>{direction}</b> | Harga: <b>{fmt_price(px)}</b>\n"
                f"Trade selesai dengan profit penuh di TP 2 (<b>{fmt_price(tp2)}</b>).\n"
                f"<i>{now_wib}</i>"
            )
            color = 3066993
            note = "Full TP2 tercapai"
        elif event == "BEP_HIT":
            title = f"⚖️ BEP HIT — {iid} ({sig['direction']})"
            msg = (
                f"<b>⚖️ BEP HIT — {iid} ({sig['bar']})</b>\n"
                f"Arah: <b>{direction}</b> | Harga kembali ke BEP <b>{fmt_price(avg_e)}</b>.\n"
                f"Sisa 50% posisi ditutup impas (profit TP 1 tetap aman).\n"
                f"<i>{now_wib}</i>"
            )
            color = 15844367
            note = "Ditutup di BEP setelah TP1"
        elif event == "EXPIRED":
            title = f"⏱️ EXPIRED — {iid} ({sig['direction']})"
            msg = (
                f"<b>⏱️ EXPIRED — {iid} ({sig['bar']})</b>\n"
                f"Arah: <b>{direction}</b> | Harga: <b>{fmt_price(px)}</b>\n"
                f"Sinyal melewati batas waktu {max_age_hours:g} jam tanpa menyentuh TP/SL dan dikeluarkan dari pelacakan.\n"
                f"<i>{now_wib}</i>"
            )
            color = 9807270
            note = f"Kedaluwarsa > {max_age_hours:g} jam"
        else:  # SL_HIT
            state["daily_sl"]["count"] = int(state["daily_sl"].get("count", 0)) + 1
            title = f"🛑 SL HIT — {iid} ({sig['direction']})"
            msg = (
                f"<b>🛑 SL HIT — {iid} ({sig['bar']})</b>\n"
                f"Arah: <b>{direction}</b> | Harga: <b>{fmt_price(px)}</b> (SL: {fmt_price(sl)})\n"
                f"SL Harian: <b>{state['daily_sl']['count']}x</b>\n"
                f"<i>{now_wib}</i>"
            )
            color = 15158332
            note = f"SL Harian ke-{state['daily_sl']['count']}"

        print(f"\n[TRACKER] {title} @ {fmt_price(px)} ({note})")
        send_telegram(tg_token, tg_chat_id, msg)
        send_discord(discord_url, title, msg, color=color)
        send_custom_webhook(custom_webhook_url, {
            "action": event,
            "symbol": iid,
            "tf": sig["bar"],
            "direction": direction,
            "score": sig.get("score", 0),
            "price": px,
            "entry1": sig.get("entry1"),
            "entry2": sig.get("entry2"),
            "avg_entry": avg_e,
            "sl": sig["sl"],
            "tp1": tp1,
            "tp2": tp2,
            "timestamp": int(time.time() * 1000),
        })
        append_signal_csv(csv_path, {
            "timestamp_wib": now_wib,
            "event": event,
            "inst_id": iid,
            "timeframe": sig["bar"],
            "direction": direction,
            "score": sig.get("score", 0),
            "price": px,
            "entry1": sig.get("entry1"),
            "entry2": sig.get("entry2"),
            "avg_entry": avg_e,
            "sl": sig["sl"],
            "tp1": tp1,
            "tp2": tp2,
            "note": note,
        })

    state["active_signals"] = remaining
    return changed


def evaluate_signal(
    inst_id: str,
    bar: str = "15m",
    htf_bar: str = "1H",
    balance_usdt: float = 0.0,
    alloc_pct: float = 50.0,
    leverage: float = 10.0,
    fee_rt_pct: float = 0.07,
    min_profit_usd: float = 0.0,
    require_min_profit: bool = False,
    min_score_req: int = 4,
    adx_min: float = 18.0,
    rvol_min: float = 1.15,
    min_atr_pct: float = 0.0,
    max_funding_pct: float = 0.0,
    use_adx_filter: bool = True,
    use_trend_filter: bool = True,
    use_mtf_filter: bool = True,
    use_vwap_filter: bool = False,
    swing_len: int = 8,
    e1_atr_mult: float = 0.25,
    e2_atr_mult: float = 1.50,
    sl_atr_mult: float = 1.50,
    tp1_rr: float = 1.20,
    tp2_rr: float = 2.20,
    exchange: str = "bybit",
) -> tuple[str | None, int | None, int, str, dict | None]:
    """
    Evaluates signal matching okx_ema_rsi_signal.pine (v3.3 ULTRA).
    Returns (signal_dir, candle_ts, confluence_score, formatted_message, signal_meta).
    """
    bar = normalize_bar(bar)
    htf_bar = normalize_bar(htf_bar)

    candles = fetch_candles(inst_id, bar=bar, limit=300, exchange=exchange)
    if len(candles) < 205:
        return None, None, 0, f"{inst_id}: candle LTF belum cukup untuk EMA 200 ({len(candles)} candle)", None

    htf_candles = fetch_candles(inst_id, bar=htf_bar, limit=300, exchange=exchange) if use_mtf_filter else []
    if use_mtf_filter and len(htf_candles) < 205:
        return None, None, 0, f"{inst_id}: candle HTF ({htf_bar}) belum cukup untuk MTF EMA 200 ({len(htf_candles)} candle)", None

    closes = [c["close"] for c in candles]
    volumes = [c["vol"] for c in candles]

    ema_fast = calc_ema(closes, 9)
    ema_slow = calc_ema(closes, 21)
    ema_mid = calc_ema(closes, 50)
    ema_trend = calc_ema(closes, 200)
    rsi = calc_rsi(closes, 14)
    atr = calc_atr(candles, 14)
    vol_sma = calc_sma(volumes, 20)
    di_plus, di_minus, adx = calc_dmi_adx(candles, 14)
    macd_line, sig_line, macd_hist = calc_macd(closes, 12, 26, 9)
    vwap_val = calc_vwap(candles, lookback=50)

    curr_close = closes[-1]
    curr_open = candles[-1]["open"]
    curr_ts = candles[-1]["ts"]
    curr_fast = ema_fast[-1] if ema_fast[-1] is not None else curr_close
    curr_slow = ema_slow[-1] if ema_slow[-1] is not None else curr_close
    curr_mid = ema_mid[-1] if ema_mid[-1] is not None else curr_slow
    prev_fast = ema_fast[-2] if ema_fast[-2] is not None else curr_close
    prev_slow = ema_slow[-2] if ema_slow[-2] is not None else curr_close

    # Real EMA 200 (guaranteed by >=205 candles)
    curr_trend = ema_trend[-1]
    if curr_trend is None:
        return None, curr_ts, 0, f"{inst_id}: EMA 200 LTF belum siap", None

    mtf_bull = False
    mtf_bear = False
    if use_mtf_filter:
        htf_closes = [c["close"] for c in htf_candles]
        htf_ema200_series = calc_ema(htf_closes, 200)
        htf_close = htf_closes[-1]
        htf_ema200 = htf_ema200_series[-1]
        if htf_ema200 is None:
            return None, curr_ts, 0, f"{inst_id}: MTF EMA 200 ({htf_bar}) belum siap", None
        mtf_bull = htf_close > htf_ema200
        mtf_bear = htf_close < htf_ema200

    curr_rsi = rsi[-1] if rsi[-1] is not None else 50.0
    curr_atr = atr[-1] if atr[-1] is not None else (curr_close * 0.015)
    atr_pct = (curr_atr / curr_close) * 100.0 if curr_close > 0 else 0.0
    curr_vol = volumes[-1]
    curr_vol_sma = vol_sma[-1] if vol_sma[-1] is not None else 0.0
    rvol = (curr_vol / curr_vol_sma) if curr_vol_sma > 0 else 0.0

    curr_adx = adx[-1] if adx[-1] is not None else 0.0
    curr_dip = di_plus[-1] if di_plus[-1] is not None else 0.0
    curr_dim = di_minus[-1] if di_minus[-1] is not None else 0.0

    curr_m_line = macd_line[-1] if macd_line[-1] is not None else 0.0
    curr_s_line = sig_line[-1] if sig_line[-1] is not None else 0.0
    curr_m_hist = macd_hist[-1] if macd_hist[-1] is not None else 0.0
    prev_m_hist = macd_hist[-2] if macd_hist[-2] is not None else 0.0

    # Swing high / low
    lookback_candles = candles[-swing_len:]
    swing_low = min(c["low"] for c in lookback_candles)
    swing_high = max(c["high"] for c in lookback_candles)
    # Confluence factors (0-7) matching Pine v3.1 ULTRA
    trend_bull = curr_close > curr_trend
    trend_bear = curr_close < curr_trend
    stack_bull = (curr_fast > curr_slow) and (curr_slow > curr_mid)
    stack_bear = (curr_fast < curr_slow) and (curr_slow < curr_mid)
    adx_ok = curr_adx >= adx_min
    di_bull = adx_ok and (curr_dip > curr_dim)
    di_bear = adx_ok and (curr_dim > curr_dip)
    vwap_bull = curr_close > vwap_val
    vwap_bear = curr_close < vwap_val
    macd_bull = (curr_m_line > curr_s_line) and (curr_m_hist >= prev_m_hist)
    macd_bear = (curr_m_line < curr_s_line) and (curr_m_hist <= prev_m_hist)
    vol_strong = rvol >= rvol_min

    long_score = (
        (1 if trend_bull else 0) +
        (1 if mtf_bull else 0) +
        (1 if stack_bull else 0) +
        (1 if di_bull else 0) +
        (1 if vwap_bull else 0) +
        (1 if macd_bull else 0) +
        (1 if vol_strong else 0)
    )

    short_score = (
        (1 if trend_bear else 0) +
        (1 if mtf_bear else 0) +
        (1 if stack_bear else 0) +
        (1 if di_bear else 0) +
        (1 if vwap_bear else 0) +
        (1 if macd_bear else 0) +
        (1 if vol_strong else 0)
    )

    # Crossover conditions (confirmed closed candle)
    raw_long = (prev_fast <= prev_slow and curr_fast > curr_slow and 40 < curr_rsi < 68 and curr_close > curr_open)
    raw_short = (prev_fast >= prev_slow and curr_fast < curr_slow and 32 < curr_rsi < 60 and curr_close < curr_open)

    atr_ok = atr_pct >= min_atr_pct
    long_cond = (
        atr_ok
        and raw_long
        and long_score >= min_score_req
        and (not use_adx_filter or adx_ok)
        and (not use_trend_filter or trend_bull)
        and (not use_mtf_filter or mtf_bull)
        and (not use_vwap_filter or vwap_bull)
    )
    short_cond = (
        atr_ok
        and raw_short
        and short_score >= min_score_req
        and (not use_adx_filter or adx_ok)
        and (not use_trend_filter or trend_bear)
        and (not use_mtf_filter or mtf_bear)
        and (not use_vwap_filter or vwap_bear)
    )

    signal = None
    score = 0
    reason = ""

    if long_cond:
        signal = "LONG"
        score = long_score
        reason = f"EMA9 Golden Cross EMA21 | Skor {score}/7"
    elif short_cond:
        signal = "SHORT"
        score = short_score
        reason = f"EMA9 Death Cross EMA21 | Skor {score}/7"

    if score >= 6:
        star = "★★★ A+"
    elif score >= 4:
        star = "★ STRONG"
    else:
        star = "NORMAL"

    ts_str = datetime.fromtimestamp(curr_ts / 1000, tz=WIB).strftime("%Y-%m-%d %H:%M WIB")
    bias = "BULLISH" if trend_bull else "BEARISH"
    mtf_tag = f"MTF:{'BULL' if mtf_bull else 'BEAR'}" if use_mtf_filter else "MTF:OFF"
    disp_score = long_score if trend_bull else short_score
    state_tag = f"Skor:{disp_score}/7" + ("" if adx_ok else " [SW]") + ("" if atr_ok else " [LOW-ATR]")

    term_summary = (
        f"[{ts_str}] {inst_id:<15} ({bar}) | {bias:<7} | {mtf_tag:<8} | {state_tag:<14} | "
        f"Harga: {fmt_price(curr_close):<10} | RSI: {curr_rsi:4.1f} | ADX: {curr_adx:4.1f} | "
        f"RVOL: {rvol:4.2f}x | ATR: {atr_pct:4.2f}%"
    )

    if signal:
        if signal == "LONG":
            entry1 = curr_close - curr_atr * e1_atr_mult
            entry2 = curr_close - curr_atr * e2_atr_mult
            avg_entry = (entry1 + entry2) / 2.0
            sl_raw = min(swing_low - curr_atr * 0.2, avg_entry - curr_atr * sl_atr_mult)
            risk = max(avg_entry - sl_raw, curr_atr * 0.8)
            sl = avg_entry - risk
            tp1 = avg_entry + risk * tp1_rr
            tp2 = avg_entry + risk * tp2_rr
        else:
            entry1 = curr_close + curr_atr * e1_atr_mult
            entry2 = curr_close + curr_atr * e2_atr_mult
            avg_entry = (entry1 + entry2) / 2.0
            sl_raw = max(swing_high + curr_atr * 0.2, avg_entry + curr_atr * sl_atr_mult)
            risk = max(sl_raw - avg_entry, curr_atr * 0.8)
            sl = avg_entry + risk
            tp1 = avg_entry - risk * tp1_rr
            tp2 = avg_entry - risk * tp2_rr

        rr_est = (tp1_rr + tp2_rr) / 2.0
        pos = calc_position_metrics(
            avg_entry=avg_entry,
            tp1=tp1,
            tp2=tp2,
            sl=sl,
            balance_usdt=balance_usdt,
            alloc_pct=alloc_pct,
            leverage=leverage,
            fee_rt_pct=fee_rt_pct,
        )

        use_sizing = balance_usdt > 0
        if require_min_profit and use_sizing and min_profit_usd > 0 and pos["total_tp_net"] < min_profit_usd:
            skip_msg = (
                f"{term_summary} | [SKIP] Potensi TP bersih ${pos['total_tp_net']:.2f} "
                f"< target ${min_profit_usd:.2f}"
            )
            return None, curr_ts, score, skip_msg, None

        deriv = fetch_derivatives_info(inst_id, exchange=exchange)
        f_pct = deriv.get("funding_pct")
        oi_usd = deriv.get("oi_usd")
        if max_funding_pct > 0 and f_pct is not None:
            if (signal == "LONG" and f_pct > max_funding_pct) or (signal == "SHORT" and f_pct < -max_funding_pct):
                skip_msg = (
                    f"{term_summary} | [SKIP] Funding Rate ekstrem ({f_pct:+.4f}% vs maks ±{max_funding_pct:.4f}%)"
                )
                return None, curr_ts, score, skip_msg, None

        deriv_line = ""
        if f_pct is not None or oi_usd is not None:
            f_str = f"{f_pct:+.4f}%" if f_pct is not None else "-"
            oi_str = f"${oi_usd / 1_000_000:.2f}M" if oi_usd is not None else "-"
            deriv_line = f"<b>Funding / OI:</b> {f_str} | Open Interest: {oi_str}\n"

        liq_warning = ""
        if leverage > 1.0 and pos["sl_pct"] >= (pos["liq_dist_pct"] * 0.75):
            liq_warning = (
                f"\n<b>⚠️ PERINGATAN LIKUIDASI:</b> Jarak SL (-{pos['sl_pct']:.2f}%) terlalu dekat "
                f"dengan estimasi likuidasi {leverage:g}x (~{pos['liq_dist_pct']:.1f}%). Kecilkan leverage/skip!"
            )

        lev_label = f"{leverage:g}x" if leverage > 1 else "SPOT 1x"
        avg_tp_pct = (pos["tp1_pct"] + pos["tp2_pct"]) / 2.0
        tp_roe_pct = avg_tp_pct * leverage
        sl_roe_pct = pos["sl_pct"] * leverage

        if use_sizing:
            target_status = ""
            if min_profit_usd > 0:
                target_status = (
                    f" — ✅ TERCAPAI (≥ ${min_profit_usd:.2f})"
                    if pos["total_tp_net"] >= min_profit_usd
                    else f" — ⚠️ DI BAWAH TARGET (< ${min_profit_usd:.2f})"
                )
            entry_section = (
                f"• <b>Entry 1 (50%, -{e1_atr_mult:.2f}x ATR):</b> {fmt_price(entry1)} | Margin ~${pos['entry_margin_each']:.2f} (Pos ${pos['entry_notional_each']:.2f})\n"
                f"• <b>Entry 2 (50%, -{e2_atr_mult:.2f}x ATR):</b> {fmt_price(entry2)} | Margin ~${pos['entry_margin_each']:.2f} (Pos ${pos['entry_notional_each']:.2f})\n"
                f"• <b>Avg Entry (jika 2x terisi):</b> {fmt_price(avg_entry)} | Total Pos ${pos['notional_total']:.2f} ({lev_label})\n\n"
            )
            tp_section = (
                f"<b>🎯 Target Profit (TP) & Est. Bersih (setelah fee ~{fee_rt_pct:.2f}%):</b>\n"
                f"• <b>TP 1 (50%):</b> {fmt_price(tp1)} (+{pos['tp1_pct']:.2f}%) | Net ~${pos['tp1_net']:.2f}\n"
                f"• <b>TP 2 (50%):</b> {fmt_price(tp2)} (+{pos['tp2_pct']:.2f}%) | Net ~${pos['tp2_net']:.2f}\n"
                f"• <b>Total TP1+TP2 (2x entry terisi):</b> ~<b>${pos['total_tp_net']:.2f}</b>{target_status}\n"
                f"• <b>Jika TP1 HIT lalu BEP:</b> ~${pos['tp1_bep_net']:.2f}\n"
                f"<i>(Catatan: jika hanya Entry 1 yang terisi, profit & rugi ≈ 50% dari angka di atas)</i>\n\n"
            )
            sl_line = f"• <b>SL Wajib:</b> {fmt_price(sl)} (-{pos['sl_pct']:.2f}%) | Est. Rugi ~-${pos['sl_net_loss']:.2f}\n"
            fee_line = f"• <b>Est. Fee Round-Trip:</b> ~${pos['fee_total']:.3f} | <b>R:R Est:</b> 1 : {rr_est:.2f}{liq_warning}\n\n"
            footer_line = f"<i>Saldo: ${balance_usdt:.2f} | Margin/Trade: ${pos['total_margin']:.2f} ({alloc_pct:g}%) | {lev_label}\n"
        else:
            entry_section = (
                f"• <b>Entry 1 (50%, -{e1_atr_mult:.2f}x ATR):</b> {fmt_price(entry1)}\n"
                f"• <b>Entry 2 (50%, -{e2_atr_mult:.2f}x ATR):</b> {fmt_price(entry2)}\n"
                f"• <b>Avg Entry (jika 2x terisi):</b> {fmt_price(avg_entry)} | Mode Universal ({lev_label})\n\n"
            )
            tp_section = (
                f"<b>🎯 Target Profit (TP) & Est. ROE ({lev_label}):</b>\n"
                f"• <b>TP 1 (50%):</b> {fmt_price(tp1)} (+{pos['tp1_pct']:.2f}% | ROE +{pos['tp1_pct'] * leverage:.1f}%)\n"
                f"• <b>TP 2 (50%):</b> {fmt_price(tp2)} (+{pos['tp2_pct']:.2f}% | ROE +{pos['tp2_pct'] * leverage:.1f}%)\n"
                f"• <b>Avg TP1+TP2:</b> +{avg_tp_pct:.2f}% (ROE +{tp_roe_pct:.1f}%)\n\n"
            )
            sl_line = f"• <b>SL Wajib:</b> {fmt_price(sl)} (-{pos['sl_pct']:.2f}% | ROE -{sl_roe_pct:.1f}%)\n"
            fee_line = f"• <b>Est. Fee Round-Trip:</b> ~{fee_rt_pct:.2f}% dari notional | <b>R:R Est:</b> 1 : {rr_est:.2f}{liq_warning}\n\n"
            footer_line = f"<i>Mode Universal (tanpa default modal — atur sendiri margin sesuai risiko) | {lev_label}\n"

        alert_msg = (
            f"<b>🚨 SINYAL {signal} {star} — {inst_id} ({bar} | HTF {htf_bar})</b>\n"
            f"<b>Konfluensi:</b> {score}/7 | {reason}\n"
            f"<b>Harga:</b> {fmt_price(curr_close)} | RSI: {curr_rsi:.1f} | ADX: {curr_adx:.1f} | RVOL: {rvol:.2f}x | ATR: {atr_pct:.2f}%\n"
            f"{deriv_line}\n"
            f"<b>📋 Rencana LIMIT ORDER (Pecah 50% / 50% — Pine v3.3):</b>\n"
            f"{entry_section}"
            f"{tp_section}"
            f"<b>🛡️ Manajemen Proteksi:</b>\n"
            f"{sl_line}"
            f"• <b>Auto BEP:</b> Setelah TP 1 HIT, geser SL ke {fmt_price(avg_entry)}\n"
            f"{fee_line}"
            f"{footer_line}"
            f"Waktu Candle: {ts_str}</i>"
        )
        signal_meta = {
            "version": "3.8",
            "inst_id": inst_id,
            "bar": bar,
            "htf_bar": htf_bar,
            "direction": signal,
            "score": score,
            "price": curr_close,
            "entry1": entry1,
            "entry2": entry2,
            "avg_entry": avg_entry,
            "sl": sl,
            "tp1": tp1,
            "tp2": tp2,
            "rsi": curr_rsi,
            "adx": curr_adx,
            "rvol": rvol,
            "atr_pct": atr_pct,
            "funding_pct": f_pct,
            "oi_usd": oi_usd,
            "opened_ts": curr_ts,
            "opened_wib": ts_str,
            "status": "OPEN",
            "daily_sl_count": daily_sl_count,
            "daily_sl_limit": args.daily_sl,
        }
        return signal, curr_ts, score, alert_msg, signal_meta

    return None, curr_ts, disp_score, term_summary, None


def run_backtest(
    pairs: list[str],
    bar: str,
    htf_bar: str,
    total_candles: int = 500,
    min_score_req: int = 4,
    adx_min: float = 18.0,
    rvol_min: float = 1.15,
    min_atr_pct: float = 0.0,
    use_mtf_filter: bool = True,
    use_vwap_filter: bool = False,
    cooldown_bars: int = 5,
    leverage: float = 10.0,
    fee_rt_pct: float = 0.07,
    swing_len: int = 8,
    e1_atr_mult: float = 0.25,
    e2_atr_mult: float = 1.50,
    sl_atr_mult: float = 1.50,
    tp1_rr: float = 1.20,
    tp2_rr: float = 2.20,
    exchange: str = "bybit",
) -> None:
    """Fast CLI backtest over historical candles matching Pine v3.3 ULTRA rules."""
    ex_label = EXCHANGE_LABELS.get(exchange, exchange.upper())
    print("=" * 72)
    print(f"📊 BACKTEST MODE ({ex_label}) — {len(pairs)} pair | TF: {bar} | HTF: {htf_bar} | Candle: {total_candles}")
    print(f"Filter: Skor >= {min_score_req}/7 | ADX >= {adx_min:g} | RVOL >= {rvol_min:.2f}x | Lev: {leverage:g}x")
    print("=" * 72)

    agg_trades = 0
    agg_wins = 0
    agg_bep = 0
    agg_losses = 0
    agg_pnl_pct = 0.0
    gross_win_pct = 0.0
    gross_loss_pct = 0.0

    for inst_id in pairs:
        try:
            candles = fetch_candles_history(inst_id, bar=bar, total_limit=total_candles, exchange=exchange)
            if len(candles) < 210:
                print(f"[SKIP] {inst_id}: candle tidak cukup ({len(candles)})")
                continue

            htf_candles = fetch_candles_history(inst_id, bar=htf_bar, total_limit=max(300, total_candles), exchange=exchange) if use_mtf_filter else []
            htf_closes = [c["close"] for c in htf_candles]
            htf_ema200 = calc_ema(htf_closes, 200) if htf_candles else []

            closes = [c["close"] for c in candles]
            volumes = [c["vol"] for c in candles]
            ema_fast = calc_ema(closes, 9)
            ema_slow = calc_ema(closes, 21)
            ema_mid = calc_ema(closes, 50)
            ema_trend = calc_ema(closes, 200)
            rsi = calc_rsi(closes, 14)
            atr = calc_atr(candles, 14)
            vol_sma = calc_sma(volumes, 20)
            di_plus, di_minus, adx = calc_dmi_adx(candles, 14)
            macd_line, sig_line, macd_hist = calc_macd(closes, 12, 26, 9)

            pair_lev = leverage if is_perp_symbol(inst_id, exchange) else 1.0
            trades = 0
            wins = 0
            beps = 0
            losses = 0
            pair_pnl = 0.0
            last_sig_idx = -999
            htf_ptr = 0

            i = 205
            while i < len(candles) - 2:
                curr_ts = candles[i]["ts"]
                mtf_bull = False
                mtf_bear = False
                if use_mtf_filter and htf_candles:
                    while htf_ptr + 1 < len(htf_candles) and htf_candles[htf_ptr + 1]["ts"] <= curr_ts:
                        htf_ptr += 1
                    htf_e200 = htf_ema200[htf_ptr] if htf_ptr < len(htf_ema200) else None
                    if htf_e200 is not None:
                        mtf_bull = htf_candles[htf_ptr]["close"] > htf_e200
                        mtf_bear = htf_candles[htf_ptr]["close"] < htf_e200

                if ema_trend[i] is None or ema_fast[i] is None or ema_slow[i] is None or ema_fast[i - 1] is None or ema_slow[i - 1] is None:
                    i += 1
                    continue

                if (i - last_sig_idx) < cooldown_bars:
                    i += 1
                    continue

                c_close = closes[i]
                c_open = candles[i]["open"]
                c_fast, c_slow = ema_fast[i], ema_slow[i]
                p_fast, p_slow = ema_fast[i - 1], ema_slow[i - 1]
                c_mid = ema_mid[i] if ema_mid[i] is not None else c_slow
                c_trend = ema_trend[i]
                c_rsi = rsi[i] if rsi[i] is not None else 50.0
                c_atr = atr[i] if atr[i] is not None else (c_close * 0.015)
                atr_pct = (c_atr / c_close) * 100.0 if c_close > 0 else 0.0
                c_vsma = vol_sma[i] if vol_sma[i] is not None else 0.0
                rvol = (volumes[i] / c_vsma) if c_vsma > 0 else 0.0
                c_adx = adx[i] if adx[i] is not None else 0.0
                c_dip = di_plus[i] if di_plus[i] is not None else 0.0
                c_dim = di_minus[i] if di_minus[i] is not None else 0.0
                c_ml = macd_line[i] if macd_line[i] is not None else 0.0
                c_sl = sig_line[i] if sig_line[i] is not None else 0.0
                c_mh = macd_hist[i] if macd_hist[i] is not None else 0.0
                p_mh = macd_hist[i - 1] if macd_hist[i - 1] is not None else 0.0
                vwap_val = calc_vwap(candles[: i + 1], lookback=50)

                adx_ok = c_adx >= adx_min
                trend_bull = c_close > c_trend
                trend_bear = c_close < c_trend
                vwap_bull = c_close > vwap_val
                vwap_bear = c_close < vwap_val

                long_score = (
                    (1 if trend_bull else 0) + (1 if mtf_bull else 0)
                    + (1 if (c_fast > c_slow > c_mid) else 0)
                    + (1 if (adx_ok and c_dip > c_dim) else 0)
                    + (1 if vwap_bull else 0)
                    + (1 if (c_ml > c_sl and c_mh >= p_mh) else 0)
                    + (1 if rvol >= rvol_min else 0)
                )
                short_score = (
                    (1 if trend_bear else 0) + (1 if mtf_bear else 0)
                    + (1 if (c_fast < c_slow < c_mid) else 0)
                    + (1 if (adx_ok and c_dim > c_dip) else 0)
                    + (1 if vwap_bear else 0)
                    + (1 if (c_ml < c_sl and c_mh <= p_mh) else 0)
                    + (1 if rvol >= rvol_min else 0)
                )

                raw_long = (p_fast <= p_slow and c_fast > c_slow and 40 < c_rsi < 68 and c_close > c_open)
                raw_short = (p_fast >= p_slow and c_fast < c_slow and 32 < c_rsi < 60 and c_close < c_open)
                atr_ok = atr_pct >= min_atr_pct

                sig_dir = None
                if atr_ok and raw_long and long_score >= min_score_req and adx_ok and trend_bull and (not use_mtf_filter or mtf_bull) and (not use_vwap_filter or vwap_bull):
                    sig_dir = "LONG"
                elif atr_ok and raw_short and short_score >= min_score_req and adx_ok and trend_bear and (not use_mtf_filter or mtf_bear) and (not use_vwap_filter or vwap_bear):
                    sig_dir = "SHORT"

                if not sig_dir:
                    i += 1
                    continue

                last_sig_idx = i
                lb = candles[max(0, i - swing_len + 1) : i + 1]
                sw_low = min(c["low"] for c in lb)
                sw_high = max(c["high"] for c in lb)

                if sig_dir == "LONG":
                    e1 = c_close - c_atr * e1_atr_mult
                    e2 = c_close - c_atr * e2_atr_mult
                    avg_e = (e1 + e2) / 2.0
                    sl_raw = min(sw_low - c_atr * 0.2, avg_e - c_atr * sl_atr_mult)
                    risk = max(avg_e - sl_raw, c_atr * 0.8)
                    sl = avg_e - risk
                    tp1 = avg_e + risk * tp1_rr
                    tp2 = avg_e + risk * tp2_rr
                else:
                    e1 = c_close + c_atr * e1_atr_mult
                    e2 = c_close + c_atr * e2_atr_mult
                    avg_e = (e1 + e2) / 2.0
                    sl_raw = max(sw_high + c_atr * 0.2, avg_e + c_atr * sl_atr_mult)
                    risk = max(sl_raw - avg_e, c_atr * 0.8)
                    sl = avg_e + risk
                    tp1 = avg_e - risk * tp1_rr
                    tp2 = avg_e - risk * tp2_rr

                tp1_hit = False
                outcome_pct = 0.0
                j = i + 1
                while j < len(candles):
                    hi = candles[j]["high"]
                    lo = candles[j]["low"]
                    if sig_dir == "LONG":
                        if not tp1_hit:
                            if lo <= sl:
                                outcome_pct = -((avg_e - sl) / avg_e) * 100.0
                                losses += 1
                                break
                            if hi >= tp2:
                                outcome_pct = (((tp1 - avg_e) * 0.5 + (tp2 - avg_e) * 0.5) / avg_e) * 100.0
                                wins += 1
                                break
                            if hi >= tp1:
                                tp1_hit = True
                        else:
                            if hi >= tp2:
                                outcome_pct = (((tp1 - avg_e) * 0.5 + (tp2 - avg_e) * 0.5) / avg_e) * 100.0
                                wins += 1
                                break
                            if lo <= avg_e:
                                outcome_pct = (((tp1 - avg_e) * 0.5) / avg_e) * 100.0
                                beps += 1
                                break
                    else:
                        if not tp1_hit:
                            if hi >= sl:
                                outcome_pct = -((sl - avg_e) / avg_e) * 100.0
                                losses += 1
                                break
                            if lo <= tp2:
                                outcome_pct = (((avg_e - tp1) * 0.5 + (avg_e - tp2) * 0.5) / avg_e) * 100.0
                                wins += 1
                                break
                            if lo <= tp1:
                                tp1_hit = True
                        else:
                            if lo <= tp2:
                                outcome_pct = (((avg_e - tp1) * 0.5 + (avg_e - tp2) * 0.5) / avg_e) * 100.0
                                wins += 1
                                break
                            if hi >= avg_e:
                                outcome_pct = (((avg_e - tp1) * 0.5) / avg_e) * 100.0
                                beps += 1
                                break
                    j += 1
                else:
                    i += 1
                    continue

                net_roe = (outcome_pct - fee_rt_pct) * pair_lev
                trades += 1
                pair_pnl += net_roe
                if net_roe >= 0:
                    gross_win_pct += net_roe
                else:
                    gross_loss_pct += abs(net_roe)
                i = j + 1

            wr = ((wins + beps) / trades * 100.0) if trades > 0 else 0.0
            print(f"{inst_id:<16} | Trades: {trades:3d} | TP2: {wins:2d} | TP1+BEP: {beps:2d} | SL: {losses:2d} | WinRate: {wr:5.1f}% | Net ROE: {pair_pnl:+7.1f}%")
            agg_trades += trades
            agg_wins += wins
            agg_bep += beps
            agg_losses += losses
            agg_pnl_pct += pair_pnl
        except Exception as e:
            print(f"[ERROR] Backtest {inst_id}: {e}")

    print("-" * 72)
    agg_wr = ((agg_wins + agg_bep) / agg_trades * 100.0) if agg_trades > 0 else 0.0
    pf = (gross_win_pct / gross_loss_pct) if gross_loss_pct > 0 else (99.9 if gross_win_pct > 0 else 0.0)
    print(f"TOTAL ({agg_trades} trades) | TP2: {agg_wins} | TP1+BEP: {agg_bep} | SL: {agg_losses} | WinRate: {agg_wr:.1f}% | PF: {pf:.2f} | Total Net ROE: {agg_pnl_pct:+.1f}%")
    print("=" * 72)


# CLI and main polling loop

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Multi-Exchange Signal Bot (Bybit, OKX, Binance USDT Perpetual)",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "--exchange",
        type=str,
        default=os.getenv("EXCHANGE", "bybit").lower(),
        choices=["bybit", "okx", "binance"],
        help="Exchange target: bybit (default), okx, atau binance",
    )
    parser.add_argument(
        "--pairs",
        type=str,
        default=os.getenv("PAIRS", "all"),
        help="Daftar pair pisahkan koma, 'all' (semua koin aktif), atau 'top' (top N volume)",
    )
    parser.add_argument(
        "--top",
        type=int,
        default=int(os.getenv("TOP_N", "0")),
        help="Batas N koin saat --pairs top (0 = semua koin aktif tanpa batas)",
    )
    parser.add_argument(
        "--inst-type",
        type=str,
        default=os.getenv("INST_TYPE", "SWAP"),
        choices=["SPOT", "SWAP", "ALL"],
        help="Tipe market di OKX: SWAP (Futures), SPOT, atau ALL (keduanya)",
    )
    parser.add_argument(
        "--quote",
        type=str,
        default=os.getenv("QUOTE_CCY", "USDT"),
        help="Filter quote currency (USDT, USDC, atau ALL untuk semua quote)",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=int(os.getenv("WORKERS", "6")),
        help="Jumlah thread paralel untuk scan banyak koin sekaligus",
    )
    parser.add_argument(
        "--refresh-mins",
        type=int,
        default=int(os.getenv("REFRESH_MINS", "15")),
        help="Refresh daftar semua koin aktif OKX setiap N menit (mode all/top)",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Tampilkan status WAIT untuk setiap koin (default ringkas jika > 25 koin)",
    )
    parser.add_argument(
        "--timeframe", "--tf",
        type=str,
        default=os.getenv("TIMEFRAME", "15m"),
        help="Timeframe entry (LTF): 1m, 5m, 15m, 30m, 1H, 4H, 1D",
    )
    parser.add_argument(
        "--htf",
        type=str,
        default=os.getenv("HTF_TIMEFRAME", "1H"),
        help="Timeframe konfirmasi MTF EMA 200 (default 1H, sama dengan Pine 60)",
    )
    parser.add_argument(
        "--balance",
        type=float,
        default=float(os.getenv("BALANCE_USDT", "0.0")),
        help="Saldo modal opsional dalam USDT (0 = mode universal berbasis %% dan ROE)",
    )
    parser.add_argument(
        "--alloc-pct",
        type=float,
        default=float(os.getenv("ALLOC_PCT", "50.0")),
        help="Persentase saldo untuk margin per trade",
    )
    parser.add_argument(
        "--leverage",
        type=float,
        default=float(os.getenv("LEVERAGE", "10.0")),
        help="Leverage Futures (misal: 10 untuk 10x, 1 untuk Spot)",
    )
    parser.add_argument(
        "--fee-pct",
        type=float,
        default=float(os.getenv("FEE_ROUNDTRIP_PCT", "0.07")),
        help="Estimasi total fee round-trip OKX (%%). Default 0.07%% (maker 0.02%% + taker 0.05%%)",
    )
    parser.add_argument(
        "--min-profit-usd",
        type=float,
        default=float(os.getenv("MIN_PROFIT_USD", "0.0")),
        help="Target profit bersih minimal dalam USDT (0 = nonaktif / universal)",
    )
    parser.add_argument(
        "--require-min-profit",
        action="store_true",
        default=os.getenv("REQUIRE_MIN_PROFIT", "false").lower() in ("1", "true", "yes"),
        help="Skip sinyal jika estimasi total TP1+TP2 bersih < --min-profit-usd",
    )
    parser.add_argument(
        "--min-score",
        type=int,
        default=int(os.getenv("MIN_SCORE", "4")),
        help="Minimal skor konfluensi 0-7 (4=STRONG, 6=A+)",
    )
    parser.add_argument(
        "--adx-min",
        type=float,
        default=float(os.getenv("ADX_MIN", "18.0")),
        help="Minimal ADX anti-sideways (wajib aktif)",
    )
    parser.add_argument(
        "--rvol-min",
        type=float,
        default=float(os.getenv("RVOL_MIN", "1.15")),
        help="Minimal rasio volume (RVOL vs SMA 20)",
    )
    parser.add_argument(
        "--min-atr-pct",
        type=float,
        default=float(os.getenv("MIN_ATR_PCT", "0.0")),
        help="Minimal volatilitas ATR%% (0.0 = universal, tidak pilih-pilih koin)",
    )
    parser.add_argument(
        "--vwap-filter",
        action="store_true",
        default=os.getenv("USE_VWAP_FILTER", "false").lower() in ("1", "true", "yes"),
        help="Wajibkan harga searah VWAP",
    )
    parser.add_argument(
        "--no-mtf",
        action="store_true",
        help="Matikan filter wajib MTF EMA 200 (tidak disarankan)",
    )
    parser.add_argument(
        "--cooldown",
        type=int,
        default=int(os.getenv("COOLDOWN_BARS", "5")),
        help="Cooldown anti-spam antar sinyal per pair (jumlah candle)",
    )
    parser.add_argument(
        "--poll",
        type=int,
        default=int(os.getenv("POLL_SECONDS", "60")),
        help="Interval pengecekan market (detik)",
    )
    parser.add_argument(
        "--daily-sl",
        type=int,
        default=int(os.getenv("MAX_DAILY_SL", "2")),
        help="Batas maksimal kena SL per hari sebelum stop",
    )
    parser.add_argument(
        "--min-vol-usd",
        type=float,
        default=float(os.getenv("MIN_VOL_USD", "0.0")),
        help="Filter minimal volume 24h dalam USD (0 = tanpa filter volume)",
    )
    parser.add_argument(
        "--max-funding",
        type=float,
        default=float(os.getenv("MAX_FUNDING_PCT", "0.0")),
        help="Maksimal absolute funding rate %% (0 = nonaktif)",
    )
    parser.add_argument(
        "--discord-webhook",
        type=str,
        default=os.getenv("DISCORD_WEBHOOK_URL", ""),
        help="URL Discord Webhook untuk notifikasi",
    )
    parser.add_argument(
        "--custom-webhook",
        type=str,
        default=os.getenv("CUSTOM_WEBHOOK_URL", ""),
        help="URL Custom JSON Webhook untuk eksekusi otomatis",
    )
    parser.add_argument(
        "--state-file",
        type=str,
        default=os.getenv("STATE_FILE", "bot_state.json"),
        help="File JSON penyimpanan state aktif & cooldown",
    )
    parser.add_argument(
        "--csv-log",
        type=str,
        default=os.getenv("CSV_LOG_PATH", "signals_audit.csv"),
        help="File CSV log riwayat sinyal & event tracker",
    )
    parser.add_argument(
        "--backtest",
        action="store_true",
        help="Jalankan backtest historis alih-alih live scanning",
    )
    parser.add_argument(
        "--total-candles",
        type=int,
        default=int(os.getenv("BACKTEST_CANDLES", "500")),
        help="Jumlah candle historis untuk mode --backtest",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Jalankan pengecekan 1x saja lalu keluar",
    )
    return parser.parse_args()


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            pass
    load_env()
    args = parse_args()

    args.exchange = args.exchange.strip().lower()
    ex_label = EXCHANGE_LABELS.get(args.exchange, args.exchange.upper())
    args.timeframe = normalize_bar(args.timeframe)
    args.htf = normalize_bar(args.htf)
    tg_token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    tg_chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    discord_url = args.discord_webhook.strip()
    custom_webhook_url = args.custom_webhook.strip()

    pair_mode = args.pairs.lower().strip()
    is_dynamic_pairs = pair_mode in ("all", "top", "auto")
    top_limit = 0 if pair_mode == "all" else args.top

    def load_pairs() -> list[str]:
        if is_dynamic_pairs:
            label = "SEMUA koin aktif" if top_limit <= 0 else f"Top {top_limit} koin"
            print(f"[*] Mengambil {label} dari {ex_label} ({args.inst_type}, quote={args.quote.upper()}, min_vol=${args.min_vol_usd:,.0f})...")
            return fetch_top_volume_pairs(
                limit=top_limit,
                inst_type=args.inst_type,
                quote=args.quote,
                min_vol_usd=args.min_vol_usd,
                exchange=args.exchange,
            )
        raw_pairs = [p.strip() for p in args.pairs.split(",") if p.strip()]
        default_t = "SWAP" if args.inst_type == "ALL" else args.inst_type
        return [normalize_inst_id(p, default_type=default_t, exchange=args.exchange) for p in raw_pairs]

    pairs = load_pairs()

    if args.backtest:
        run_backtest(
            pairs=pairs,
            bar=args.timeframe,
            htf_bar=args.htf,
            total_candles=args.total_candles,
            min_score_req=args.min_score,
            adx_min=args.adx_min,
            rvol_min=args.rvol_min,
            min_atr_pct=args.min_atr_pct,
            use_mtf_filter=not args.no_mtf,
            use_vwap_filter=args.vwap_filter,
            cooldown_bars=args.cooldown,
            leverage=args.leverage,
            fee_rt_pct=args.fee_pct,
            exchange=args.exchange,
        )
        return

    bot_state = load_bot_state(args.state_file)
    last_alerted = bot_state.setdefault("last_alerted", {})
    last_alert_time = bot_state.setdefault("last_alert_time", {})
    last_pairs_refresh = time.monotonic()

    margin_usd = args.balance * (args.alloc_pct / 100.0)
    is_spot_only = args.exchange == "okx" and args.inst_type == "SPOT"
    pos_usd = margin_usd * (args.leverage if not is_spot_only else 1.0)
    lev_eff = args.leverage if not is_spot_only else 1.0

    print("=" * 70)
    print(f"🚀 {ex_label} Signal Bot v3.4 ULTRA (Multi-Exchange + State Tracker)")
    print("=" * 70)
    preview_pairs = ", ".join(pairs[:8]) + (f", ... (+{len(pairs) - 8} lainnya)" if len(pairs) > 8 else "")
    print(f"Exchange         : {ex_label} ({args.exchange})")
    print(f"Pairs ({len(pairs)})      : {preview_pairs}")
    print(f"Market / Quote   : {args.inst_type} | Quote: {args.quote.upper()} | Min Vol: ${args.min_vol_usd:,.0f}")
    print(f"Timeframe        : LTF {args.timeframe} | MTF {args.htf} ({'ON' if not args.no_mtf else 'OFF'})")
    if args.balance > 0:
        saldo_line = f"${args.balance:.2f} | Margin {args.alloc_pct:g}% (${margin_usd:.2f}) | {lev_eff:g}x (Pos ${pos_usd:.2f})"
    else:
        saldo_line = f"UNIVERSAL (tanpa default modal, basis % & ROE) | {lev_eff:g}x"
    print(f"Saldo & Leverage : {saldo_line}")
    print(f"Filter Akurasi   : Skor >= {args.min_score}/7 | ADX >= {args.adx_min:g} | RVOL >= {args.rvol_min:.2f}x")
    print(f"Tracking & State : Aktif ({len(bot_state.get('active_signals', []))} sinyal dipantau) | Maks SL: {args.daily_sl}x/hari")
    print(f"Notifikasi       : Telegram {'✅' if (tg_token and tg_chat_id) else '⚠️'} | Discord {'✅' if discord_url else '⚠️'} | Webhook {'✅' if custom_webhook_url else '⚠️'}")
    print("=" * 70)
    print("Tekan Ctrl+C untuk menghentikan bot.\n")

    alert_lock = threading.Lock()
    bar_ms = BAR_TO_MS.get(args.timeframe, 900_000)
    cooldown_sec = max(args.cooldown, 0) * (bar_ms / 1000.0)

    def scan_one(inst_id: str) -> tuple[str, str | None, int | None, str, dict | None]:
        pair_lev = args.leverage if is_perp_symbol(inst_id, args.exchange) else 1.0
        return evaluate_signal(
            inst_id=inst_id,
            bar=args.timeframe,
            htf_bar=args.htf,
            balance_usdt=args.balance,
            alloc_pct=args.alloc_pct,
            leverage=pair_lev,
            fee_rt_pct=args.fee_pct,
            min_profit_usd=args.min_profit_usd,
            require_min_profit=args.require_min_profit,
            min_score_req=args.min_score,
            adx_min=args.adx_min,
            rvol_min=args.rvol_min,
            min_atr_pct=args.min_atr_pct,
            max_funding_pct=args.max_funding,
            use_adx_filter=True,
            use_trend_filter=True,
            use_mtf_filter=not args.no_mtf,
            use_vwap_filter=args.vwap_filter,
            exchange=args.exchange,
        )

    try:
        while True:
            if is_dynamic_pairs and args.refresh_mins > 0 and (time.monotonic() - last_pairs_refresh) >= args.refresh_mins * 60:
                refreshed = load_pairs()
                if refreshed:
                    pairs = refreshed
                last_pairs_refresh = time.monotonic()

            today_wib = datetime.now(WIB).strftime("%Y-%m-%d")
            if bot_state.get("daily_sl", {}).get("date") != today_wib:
                bot_state["daily_sl"] = {"date": today_wib, "count": 0}
                save_bot_state(args.state_file, bot_state)

            daily_sl_count = int(bot_state.get("daily_sl", {}).get("count", 0))
            if daily_sl_count >= args.daily_sl:
                print(f"[STOP] Batas maksimal SL harian tercapai ({daily_sl_count}/{args.daily_sl}). Bot berhenti scan baru hari ini...")
                if bot_state.get("daily_sl", {}).get("notified_date") != today_wib:
                    warn_msg = f"⚠️ <b>PERINGATAN BATAS SL HARIAN TERCAPAI (v3.8)</b>\nBatas SL harian ({daily_sl_count}/{args.daily_sl}) tercapai. Sinyal baru diblokir untuk hari ini."
                    send_telegram(tg_token, tg_chat_id, warn_msg)
                    bot_state["daily_sl"]["notified_date"] = today_wib
                    save_bot_state(args.state_file, bot_state)
                time.sleep(60)
                continue

            # Prune stale alert entries past cooldown and 24h TTL to prevent unbounded memory growth
            now_epoch = time.time()
            alert_ttl_sec = max(ALERT_TTL_SEC, cooldown_sec)
            with alert_lock:
                expired_alert_keys = [
                    k for k, ts in last_alert_time.items()
                    if (now_epoch - float(ts)) >= alert_ttl_sec
                ]
                stale_alerted_keys = [
                    k for k, cts in last_alerted.items()
                    if k in expired_alert_keys or (k not in last_alert_time and (now_epoch * 1000.0 - float(cts)) >= alert_ttl_sec * 1000.0)
                ]
                for k in expired_alert_keys:
                    last_alert_time.pop(k, None)
                for k in stale_alerted_keys:
                    last_alerted.pop(k, None)
            if expired_alert_keys or stale_alerted_keys:
                save_bot_state(args.state_file, bot_state)

            # 1. Track active signals with latest price batch fetch
            all_tracked = bot_state.get("active_signals", [])
            if all_tracked:
                tracked_insts = list(set(s["inst_id"] for s in all_tracked))
                inst_types_needed = list(set("SWAP" if is_perp_symbol(i, args.exchange) else "SPOT" for i in tracked_insts))
                prices_map = fetch_latest_prices_map(inst_types_needed, exchange=args.exchange)
                if process_active_signals(bot_state, prices_map, tg_token, tg_chat_id, discord_url, custom_webhook_url, args.csv_log):
                    save_bot_state(args.state_file, bot_state)

            cycle_start = time.monotonic()
            quiet_mode = (len(pairs) > 25) and (not args.verbose)
            signals_found = 0
            errors_count = 0

            with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
                futures = {pool.submit(scan_one, iid): iid for iid in pairs}
                for fut in as_completed(futures):
                    iid = futures[fut]
                    try:
                        inst_id, signal, candle_ts, msg, meta = fut.result()
                        if signal and candle_ts and meta:
                            with alert_lock:
                                prev_ts = last_alerted.get(inst_id)
                                prev_time = last_alert_time.get(inst_id)
                                now_epoch = time.time()
                                if prev_time is not None and (now_epoch - prev_time) < cooldown_sec:
                                    if not quiet_mode:
                                        print(f"[COOLDOWN] {inst_id}: sinyal {signal} dilewati (anti-spam)")
                                    continue
                                if prev_ts != candle_ts:
                                    last_alerted[inst_id] = candle_ts
                                    last_alert_time[inst_id] = now_epoch
                                    signals_found += 1
                                    bot_state.setdefault("active_signals", []).append(meta)
                                    save_bot_state(args.state_file, bot_state)

                                    clean_text = msg.replace("<b>", "").replace("</b>", "").replace("<i>", "").replace("</i>", "")
                                    print("\n" + "*" * 58)
                                    print(clean_text)
                                    print("*" * 58 + "\n")

                                    send_telegram(tg_token, tg_chat_id, msg)
                                    star_title = "★★★ A+" if meta["score"] >= 6 else "★ STRONG"
                                    send_discord(discord_url, f"🚨 SINYAL {signal} {star_title} — {inst_id}", msg, color=3447003)
                                    send_custom_webhook(custom_webhook_url, {
                                        "action": "NEW_SIGNAL",
                                        **meta,
                                        "timestamp": int(time.time() * 1000),
                                    })
                                    append_signal_csv(args.csv_log, {
                                        "timestamp_wib": meta["opened_wib"],
                                        "event": f"NEW_{signal}",
                                        "inst_id": inst_id,
                                        "timeframe": meta["bar"],
                                        "direction": signal,
                                        "score": meta["score"],
                                        "price": meta["price"],
                                        "entry1": meta["entry1"],
                                        "entry2": meta["entry2"],
                                        "avg_entry": meta["avg_entry"],
                                        "sl": meta["sl"],
                                        "tp1": meta["tp1"],
                                        "tp2": meta["tp2"],
                                        "note": f"Skor {meta['score']}/7",
                                    })
                        elif not quiet_mode:
                            print(msg)
                    except Exception as e:
                        errors_count += 1
                        if not quiet_mode:
                            print(f"[ERROR] {iid}: {e}")

            elapsed = time.monotonic() - cycle_start
            now_str = datetime.now(WIB).strftime("%H:%M:%S WIB")
            print(f"[SCAN {now_str}] {len(pairs)} koin selesai dalam {elapsed:.1f}s | Sinyal: {signals_found} | Aktif: {len(bot_state.get('active_signals', []))} | Error: {errors_count}")

            if args.once:
                print("\n[INFO] Mode --once selesai.")
                break

            time.sleep(args.poll)
    except KeyboardInterrupt:
        print("\nBot dihentikan oleh pengguna.")


if __name__ == "__main__":
    main()

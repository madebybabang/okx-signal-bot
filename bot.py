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
WIB = timezone(timedelta(hours=7))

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


def fetch_json(url: str, timeout: int = 12, retries: int = 2) -> dict:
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
            headers={"User-Agent": "Mozilla/5.0 (compatible; okx-signal-bot/3.2)"},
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


def normalize_inst_id(symbol: str, default_type: str = "SWAP") -> str:
    """
    Normalizes user input symbol into a valid OKX instrument ID.
    e.g. 'SOL' -> 'SOL-USDT-SWAP' (when default_type='SWAP')
         'SOLUSDT' -> 'SOL-USDT-SWAP'
         'SOL-USDT' -> 'SOL-USDT'
         'SOL-USDT-SWAP' -> 'SOL-USDT-SWAP'
    """
    s = symbol.strip().upper()
    if s.endswith("-SWAP") or "-USDT-" in s or "-USD-" in s:
        return s
    if "-" in s:
        return s
    if s.endswith("USDT"):
        base = s[:-4]
        return f"{base}-USDT-SWAP" if default_type == "SWAP" else f"{base}-USDT"
    return f"{s}-USDT-SWAP" if default_type == "SWAP" else f"{s}-USDT"


def fetch_top_volume_pairs(limit: int = 0, inst_type: str = "SWAP", quote: str = "USDT") -> list[str]:
    """
    Fetch active pairs from OKX sorted by 24h volume.
    limit <= 0 returns ALL matching pairs without coin limit.
    inst_type='ALL' scans both SWAP and SPOT.
    quote='ALL' includes all quote currencies (USDT, USDC, BTC, etc.).
    """
    types_to_fetch = ["SWAP", "SPOT"] if inst_type.upper() == "ALL" else [inst_type.upper()]
    quote_upper = quote.strip().upper()
    all_tickers: list[dict] = []

    try:
        for itype in types_to_fetch:
            url = f"{OKX_BASE_URL}/api/v5/market/tickers?instType={itype}"
            data = fetch_json(url).get("data", [])
            for t in data:
                inst_id = t.get("instId", "")
                vol24h = float(t.get("volCcy24h", 0) or 0)
                if vol24h <= 0:
                    continue
                if quote_upper != "ALL":
                    if f"-{quote_upper}" not in inst_id:
                        continue
                all_tickers.append(t)

        all_tickers.sort(key=lambda t: float(t.get("volCcy24h", 0) or 0), reverse=True)
        seen: set[str] = set()
        result: list[str] = []
        for t in all_tickers:
            iid = t["instId"]
            if iid not in seen:
                seen.add(iid)
                result.append(iid)
        return result[:limit] if limit > 0 else result
    except Exception as e:
        print(f"[WARN] Gagal mengambil daftar pair OKX: {e}")
        if inst_type.upper() == "SPOT":
            return ["BTC-USDT", "ETH-USDT", "SOL-USDT", "DOGE-USDT", "PEPE-USDT"]
        return ["BTC-USDT-SWAP", "ETH-USDT-SWAP", "SOL-USDT-SWAP", "DOGE-USDT-SWAP", "PEPE-USDT-SWAP"]


def fetch_candles(inst_id: str, bar: str = "15m", limit: int = 300) -> list[dict]:
    """Fetch closed candles from OKX (max 300 per request), ordered oldest -> newest."""
    norm_bar = normalize_bar(bar)
    params = urllib.parse.urlencode({"instId": inst_id, "bar": norm_bar, "limit": min(limit, 300)})
    url = f"{OKX_BASE_URL}/api/v5/market/candles?{params}"
    payload = fetch_json(url)
    if payload.get("code") != "0":
        raise RuntimeError(f"OKX API error for {inst_id} ({norm_bar}): {payload.get('msg')}")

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


# ==========================================
# TECHNICAL ANALYSIS ENGINE (PURE PYTHON)
# ==========================================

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
    if len(values) <= period:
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
    """Calculates approximate rolling VWAP over lookback candles."""
    window = candles[-lookback:] if len(candles) >= lookback else candles
    cum_pv = 0.0
    cum_vol = 0.0
    for c in window:
        hlc3 = (c["high"] + c["low"] + c["close"]) / 3.0
        vol = max(c["vol"], 0.00001)
        cum_pv += hlc3 * vol
        cum_vol += vol
    return cum_pv / cum_vol if cum_vol > 0 else window[-1]["close"]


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


# ==========================================
# UNIVERSAL SIGNAL EVALUATOR (v3.1 ULTRA)
# ==========================================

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
) -> tuple[str | None, int | None, int, str]:
    """
    Evaluates signal matching okx_ema_rsi_signal.pine (v3.1 ULTRA).
    Returns (signal_dir, candle_ts, confluence_score, formatted_message).
    """
    bar = normalize_bar(bar)
    htf_bar = normalize_bar(htf_bar)

    candles = fetch_candles(inst_id, bar=bar, limit=300)
    if len(candles) < 205:
        return None, None, 0, f"{inst_id}: candle LTF belum cukup untuk EMA 200 ({len(candles)} candle)"

    htf_candles = fetch_candles(inst_id, bar=htf_bar, limit=300) if use_mtf_filter else []
    if use_mtf_filter and len(htf_candles) < 205:
        return None, None, 0, f"{inst_id}: candle HTF ({htf_bar}) belum cukup untuk MTF EMA 200 ({len(htf_candles)} candle)"

    closes = [c["close"] for c in candles]
    volumes = [c["vol"] for c in candles]

    # LTF Indicators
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

    # Current LTF values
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
        return None, curr_ts, 0, f"{inst_id}: EMA 200 LTF belum siap"

    # Real MTF EMA 200
    mtf_bull = False
    mtf_bear = False
    if use_mtf_filter:
        htf_closes = [c["close"] for c in htf_candles]
        htf_ema200_series = calc_ema(htf_closes, 200)
        htf_close = htf_closes[-1]
        htf_ema200 = htf_ema200_series[-1]
        if htf_ema200 is None:
            return None, curr_ts, 0, f"{inst_id}: MTF EMA 200 ({htf_bar}) belum siap"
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
            return None, curr_ts, score, skip_msg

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
            f"<b>Harga:</b> {fmt_price(curr_close)} | RSI: {curr_rsi:.1f} | ADX: {curr_adx:.1f} | RVOL: {rvol:.2f}x | ATR: {atr_pct:.2f}%\n\n"
            f"<b>📋 Rencana LIMIT ORDER (Pecah 50% / 50% — Pine v3.2):</b>\n"
            f"{entry_section}"
            f"{tp_section}"
            f"<b>🛡️ Manajemen Proteksi:</b>\n"
            f"{sl_line}"
            f"• <b>Auto BEP:</b> Setelah TP 1 HIT, geser SL ke {fmt_price(avg_entry)}\n"
            f"{fee_line}"
            f"{footer_line}"
            f"Waktu Candle: {ts_str}</i>"
        )
        return signal, curr_ts, score, alert_msg

    return None, curr_ts, disp_score, term_summary


# ==========================================
# MAIN RUNNER & CLI
# ==========================================

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="OKX Universal Futures/Spot Signal Bot (v3.1 ULTRA)",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "--pairs",
        type=str,
        default=os.getenv("PAIRS", "all"),
        help="Daftar pair pisahkan koma, 'all' (semua koin aktif OKX), atau 'top' (top N volume)",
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

    args.timeframe = normalize_bar(args.timeframe)
    args.htf = normalize_bar(args.htf)
    tg_token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    tg_chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()

    pair_mode = args.pairs.lower().strip()
    is_dynamic_pairs = pair_mode in ("all", "top", "auto")
    top_limit = 0 if pair_mode == "all" else args.top

    def load_pairs() -> list[str]:
        if is_dynamic_pairs:
            label = "SEMUA koin aktif" if top_limit <= 0 else f"Top {top_limit} koin"
            print(f"[*] Mengambil {label} dari OKX ({args.inst_type}, quote={args.quote.upper()})...")
            return fetch_top_volume_pairs(limit=top_limit, inst_type=args.inst_type, quote=args.quote)
        raw_pairs = [p.strip() for p in args.pairs.split(",") if p.strip()]
        default_t = "SWAP" if args.inst_type == "ALL" else args.inst_type
        return [normalize_inst_id(p, default_type=default_t) for p in raw_pairs]

    pairs = load_pairs()
    last_pairs_refresh = time.monotonic()

    margin_usd = args.balance * (args.alloc_pct / 100.0)
    pos_usd = margin_usd * (args.leverage if args.inst_type != "SPOT" else 1.0)
    lev_eff = args.leverage if args.inst_type != "SPOT" else 1.0

    print("=" * 68)
    print("🚀 OKX Universal Signal Bot v3.2 ULTRA (Unlimited Coins + Sync Pine)")
    print("=" * 68)
    preview_pairs = ", ".join(pairs[:8]) + (f", ... (+{len(pairs) - 8} lainnya)" if len(pairs) > 8 else "")
    print(f"Pairs ({len(pairs)})      : {preview_pairs}")
    print(f"Market / Quote   : {args.inst_type} | Quote: {args.quote.upper()} | Workers: {max(1, args.workers)}")
    print(f"Timeframe        : LTF {args.timeframe} | MTF {args.htf} ({'ON' if not args.no_mtf else 'OFF'})")
    if args.balance > 0:
        saldo_line = f"${args.balance:.2f} | Margin {args.alloc_pct:g}% (${margin_usd:.2f}) | {lev_eff:g}x (Pos ${pos_usd:.2f})"
    else:
        saldo_line = f"UNIVERSAL (tanpa default modal, basis % & ROE) | {lev_eff:g}x"
    target_line = (
        f"Min ${args.min_profit_usd:.2f} (Strict: {'ON' if args.require_min_profit else 'OFF'}) | Fee RT: {args.fee_pct:.2f}%"
        if (args.balance > 0 and args.min_profit_usd > 0)
        else f"NONAKTIF (universal) | Fee RT: {args.fee_pct:.2f}%"
    )
    print(f"Saldo & Leverage : {saldo_line}")
    print(f"Split Entry Pine : E1 50% (0.25x ATR) | E2 50% (1.50x ATR) | SL 1.50x ATR")
    print(f"Target Profit    : {target_line}")
    print(f"Filter Akurasi   : Skor >= {args.min_score}/7 | ADX >= {args.adx_min:g} | RVOL >= {args.rvol_min:.2f}x | ATR >= {args.min_atr_pct:.2f}%")
    print(f"Cooldown / Daily : {args.cooldown} candle | Maks SL harian: {args.daily_sl}x")
    print(f"Telegram Notif   : {'✅ AKTIF' if (tg_token and tg_chat_id) else '⚠️ NONAKTIF (Tampil di Terminal Saja)'}")
    print("=" * 68)
    print("Tekan Ctrl+C untuk menghentikan bot.\n")

    last_alerted: dict[str, int] = {}
    alert_lock = threading.Lock()
    bar_ms = BAR_TO_MS.get(args.timeframe, 900_000)
    cooldown_ms = max(args.cooldown, 0) * bar_ms

    def scan_one(inst_id: str) -> tuple[str, str | None, int | None, str]:
        pair_lev = args.leverage if inst_id.endswith("-SWAP") else 1.0
        signal, candle_ts, _score, msg = evaluate_signal(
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
            use_adx_filter=True,
            use_trend_filter=True,
            use_mtf_filter=not args.no_mtf,
            use_vwap_filter=args.vwap_filter,
        )
        return inst_id, signal, candle_ts, msg

    try:
        while True:
            if is_dynamic_pairs and args.refresh_mins > 0 and (time.monotonic() - last_pairs_refresh) >= args.refresh_mins * 60:
                refreshed = load_pairs()
                if refreshed:
                    pairs = refreshed
                last_pairs_refresh = time.monotonic()

            cycle_start = time.monotonic()
            quiet_mode = (len(pairs) > 25) and (not args.verbose)
            signals_found = 0
            errors_count = 0

            with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
                futures = {pool.submit(scan_one, iid): iid for iid in pairs}
                for fut in as_completed(futures):
                    iid = futures[fut]
                    try:
                        inst_id, signal, candle_ts, msg = fut.result()
                        if signal and candle_ts:
                            with alert_lock:
                                prev_ts = last_alerted.get(inst_id)
                                if prev_ts is not None and (candle_ts - prev_ts) < cooldown_ms:
                                    if not quiet_mode:
                                        print(f"[COOLDOWN] {inst_id}: sinyal {signal} dilewati (anti-spam {args.cooldown} candle)")
                                    continue
                                if prev_ts != candle_ts:
                                    last_alerted[inst_id] = candle_ts
                                    signals_found += 1
                                    clean_text = msg.replace("<b>", "").replace("</b>", "").replace("<i>", "").replace("</i>", "")
                                    print("\n" + "*" * 56)
                                    print(clean_text)
                                    print("*" * 56 + "\n")
                                    send_telegram(tg_token, tg_chat_id, msg)
                        elif not quiet_mode:
                            print(msg)
                    except Exception as e:
                        errors_count += 1
                        if not quiet_mode:
                            print(f"[ERROR] {iid}: {e}")

            elapsed = time.monotonic() - cycle_start
            now_str = datetime.now(WIB).strftime("%H:%M:%S WIB")
            print(f"[SCAN {now_str}] {len(pairs)} koin selesai dalam {elapsed:.1f}s | Sinyal baru: {signals_found} | Error/Skip: {errors_count}")

            if args.once:
                print("\n[INFO] Mode --once selesai.")
                break

            time.sleep(args.poll)
    except KeyboardInterrupt:
        print("\nBot dihentikan oleh pengguna.")


if __name__ == "__main__":
    main()

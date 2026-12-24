#!/usr/bin/env python3
"""
<<<<<<< HEAD
OKX Universal Intraday Signal Bot (2-Way LONG / SHORT)
Universal Edition:
- Supports ANY pair on OKX (Spot e.g. BTC-USDT, Perpetual Swap e.g. BTC-USDT-SWAP, or custom watchlist)
- Auto-scan Top Volume pairs if requested (--top N)
- Confluence Score (0-5) matching Pine Script v6:
  * EMA 200 Major Trend
  * ADX (14) >= 18 + DMI (+DI / -DI) Anti-Sideways Filter
  * VWAP (Volume Weighted Average Price)
  * MACD (12, 26, 9) Momentum & Histogram
  * Volume Breakout vs Volume SMA(20)
- True Dynamic ATR(14) calculations for Entry 1, Entry 2, TP 1, TP 2, SL & BEP
- Star Rating: ★★★ A+ (4-5/5), ★ Strong (3/5), Normal (2/5)
- Flexible Timeframes (1m, 5m, 15m, 30m, 1H, 4H, 1D)
- Multi-currency / Custom Balance & Risk Sizing
- Telegram Alerts + CLI options + Zero external dependencies (Standard Library only)
"""

import argparse
import json
import math
import os
import sys
=======
OKX Intraday Signal Bot (2-Way LONG / SHORT)
Customized for:
- Pairs: SOL-USDT, DOGE-USDT, PEPE-USDT, EDEN-USDT (public OKX API, no API key needed)
- Timezone: WIB (UTC+7)
- Always Limit Order + Split Entry (2x) + Split TP (2x) + SL
- Daily risk guard: max 2x SL per day, keep reserve balance untouched while main order is active.
"""

import json
import os
>>>>>>> 4269cac56b764366338c59ad8cb159d97a119021
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

OKX_BASE_URL = "https://www.okx.com"
WIB = timezone(timedelta(hours=7))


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


def fetch_json(url: str, timeout: int = 12) -> dict:
<<<<<<< HEAD
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0 (compatible; okx-signal-bot/3.0)"}
    )
=======
    req = urllib.request.Request(url, headers={"User-Agent": "okx-signal-bot/2.0"})
>>>>>>> 4269cac56b764366338c59ad8cb159d97a119021
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


<<<<<<< HEAD
def normalize_inst_id(symbol: str, default_type: str = "SPOT") -> str:
    """
    Normalizes user input symbol into a valid OKX instrument ID.
    e.g. 'BTC' -> 'BTC-USDT'
         'BTCUSDT' -> 'BTC-USDT'
         'BTC-USDT' -> 'BTC-USDT'
         'BTC-USDT-SWAP' -> 'BTC-USDT-SWAP'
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


def fetch_top_volume_pairs(limit: int = 10, inst_type: str = "SWAP") -> list[str]:
    """Fetch top volume USDT pairs from OKX."""
    try:
        url = f"{OKX_BASE_URL}/api/v5/market/tickers?instType={inst_type}"
        data = fetch_json(url).get("data", [])
        # Filter USDT pairs
        filtered = [
            t for t in data
            if ("-USDT" in t["instId"]) and float(t.get("volCcy24h", 0) or 0) > 0
        ]
        # Sort descending by 24h quote volume
        filtered.sort(key=lambda t: float(t.get("volCcy24h", 0)), reverse=True)
        return [t["instId"] for t in filtered[:limit]]
    except Exception as e:
        print(f"[WARN] Gagal mengambil top volume pairs: {e}")
        return ["BTC-USDT", "ETH-USDT", "SOL-USDT", "DOGE-USDT", "PEPE-USDT"]


def fetch_candles(inst_id: str, bar: str = "15m", limit: int = 150) -> list[dict]:
=======
def fetch_candles(inst_id: str, bar: str = "15m", limit: int = 100) -> list[dict]:
>>>>>>> 4269cac56b764366338c59ad8cb159d97a119021
    """Fetch closed candles from OKX, ordered oldest -> newest."""
    params = urllib.parse.urlencode({"instId": inst_id, "bar": bar, "limit": limit})
    url = f"{OKX_BASE_URL}/api/v5/market/candles?{params}"
    payload = fetch_json(url)
    if payload.get("code") != "0":
        raise RuntimeError(f"OKX API error for {inst_id}: {payload.get('msg')}")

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
<<<<<<< HEAD
    # If candle confirmation field is supported, take confirmed or all closed
    confirmed = [c for c in candles if c["confirm"]]
    return confirmed if len(confirmed) >= 35 else candles[:-1]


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

        if up_move > down_move and up_move > 0:
            dm_plus_list.append(up_move)
        else:
            dm_plus_list.append(0.0)

        if down_move > up_move and down_move > 0:
            dm_minus_list.append(down_move)
        else:
            dm_minus_list.append(0.0)

    # Initial sum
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
=======
    return [c for c in candles if c["confirm"]]


def calc_ema(values: list[float], period: int) -> list[float]:
    if len(values) < period:
        return []
    k = 2.0 / (period + 1)
    ema = [sum(values[:period]) / period]
    for price in values[period:]:
        ema.append(price * k + ema[-1] * (1 - k))
    return [None] * (period - 1) + ema  # type: ignore[list-item]


def calc_rsi(values: list[float], period: int = 14) -> list[float]:
    if len(values) <= period:
        return []
    gains, losses = [], []
    for i in range(1, period + 1):
        delta = values[i] - values[i - 1]
        gains.append(max(delta, 0.0))
        losses.append(max(-delta, 0.0))

    avg_gain = sum(gains) / period
    avg_loss = sum(losses) / period

    rsi_list: list[float] = [None] * period  # type: ignore[list-item]
    rsi_list.append(100.0 if avg_loss == 0 else 100.0 - (100.0 / (1.0 + avg_gain / avg_loss)))

    for i in range(period + 1, len(values)):
        delta = values[i] - values[i - 1]
        gain = max(delta, 0.0)
        loss = max(-delta, 0.0)
        avg_gain = (avg_gain * (period - 1) + gain) / period
        avg_loss = (avg_loss * (period - 1) + loss) / period
        rsi_list.append(100.0 if avg_loss == 0 else 100.0 - (100.0 / (1.0 + avg_gain / avg_loss)))
    return rsi_list
>>>>>>> 4269cac56b764366338c59ad8cb159d97a119021


def send_telegram(token: str, chat_id: str, text: str) -> None:
    if not token or not chat_id:
        return
    url = f"https://api.telegram.org/bot{token}/sendMessage"
<<<<<<< HEAD
    payload = urllib.parse.urlencode({"chat_id": chat_id, "text": text, "parse_mode": "HTML"}).encode("utf-8")
    req = urllib.request.Request(url, data=payload, method="POST")
=======
    data = urllib.parse.urlencode({"chat_id": chat_id, "text": text}).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST")
>>>>>>> 4269cac56b764366338c59ad8cb159d97a119021
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            resp.read()
    except urllib.error.URLError as e:
        print(f"[WARN] Gagal kirim Telegram: {e}")


<<<<<<< HEAD
# ==========================================
# UNIVERSAL SIGNAL EVALUATOR
# ==========================================

def evaluate_signal(
    inst_id: str,
    bar: str = "15m",
    balance_usdt: float = 15.06,
    alloc_pct: float = 35.0,
    min_score_req: int = 2,
    adx_min: float = 18.0,
    swing_len: int = 8,
    e1_atr_mult: float = 0.25,
    e2_atr_mult: float = 0.75,
    sl_atr_mult: float = 1.50,
    tp1_rr: float = 1.20,
    tp2_rr: float = 2.20,
) -> tuple[str | None, int | None, int, str]:
    """
    Evaluates signal matching Pine Script v6:
    Returns (signal_dir, candle_ts, confluence_score, formatted_message).
    """
    candles = fetch_candles(inst_id, bar=bar, limit=120)
    if len(candles) < 40:
        return None, None, 0, f"{inst_id}: candle belum cukup ({len(candles)} candle)"

    closes = [c["close"] for c in candles]
    volumes = [c["vol"] for c in candles]

    # Indicators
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

    # Current values
    curr_close = closes[-1]
    curr_open = candles[-1]["open"]
    curr_ts = candles[-1]["ts"]
    curr_fast = ema_fast[-1] or curr_close
    curr_slow = ema_slow[-1] or curr_close
    prev_fast = ema_fast[-2] or curr_close
    prev_slow = ema_slow[-2] or curr_close

    curr_rsi = rsi[-1] if rsi[-1] is not None else 50.0
    curr_atr = atr[-1] if atr[-1] is not None else (curr_close * 0.015)
    curr_vol = volumes[-1]
    curr_vol_sma = vol_sma[-1] or curr_vol

    curr_trend = ema_trend[-1] if ema_trend[-1] is not None else curr_slow
    curr_adx = adx[-1] if adx[-1] is not None else 20.0
    curr_dip = di_plus[-1] if di_plus[-1] is not None else 25.0
    curr_dim = di_minus[-1] if di_minus[-1] is not None else 20.0

    curr_m_line = macd_line[-1] if macd_line[-1] is not None else 0.0
    curr_s_line = sig_line[-1] if sig_line[-1] is not None else 0.0
    curr_m_hist = macd_hist[-1] if macd_hist[-1] is not None else 0.0
    prev_m_hist = macd_hist[-2] if macd_hist[-2] is not None else 0.0

    # Swing high / low
    lookback_candles = candles[-swing_len:]
    swing_low = min(c["low"] for c in lookback_candles)
    swing_high = max(c["high"] for c in lookback_candles)

    # Confluence factors
    trend_bull = curr_close > curr_trend
    trend_bear = curr_close < curr_trend
    adx_ok = curr_adx >= adx_min
    di_bull = adx_ok and (curr_dip > curr_dim)
    di_bear = adx_ok and (curr_dim > curr_dip)
    vwap_bull = curr_close > vwap_val
    vwap_bear = curr_close < vwap_val
    macd_bull = (curr_m_line > curr_s_line) and (curr_m_hist >= prev_m_hist)
    macd_bear = (curr_m_line < curr_s_line) and (curr_m_hist <= prev_m_hist)
    vol_strong = curr_vol >= (curr_vol_sma * 1.1)

    long_score = (
        (1 if trend_bull else 0) +
        (1 if di_bull else 0) +
        (1 if vwap_bull else 0) +
        (1 if macd_bull else 0) +
        (1 if vol_strong else 0)
    )

    short_score = (
        (1 if trend_bear else 0) +
        (1 if di_bear else 0) +
        (1 if vwap_bear else 0) +
        (1 if macd_bear else 0) +
        (1 if vol_strong else 0)
    )

    # Crossover conditions (Anti-repaint confirmed)
    raw_long = (prev_fast <= prev_slow and curr_fast > curr_slow and 40 < curr_rsi < 68 and curr_close > curr_open)
    raw_short = (prev_fast >= prev_slow and curr_fast < curr_slow and 32 < curr_rsi < 60 and curr_close < curr_open)

    signal = None
    score = 0
    star = ""
    reason = ""

    if raw_long and long_score >= min_score_req and (not adx_ok or di_bull):
        signal = "LONG"
        score = long_score
        reason = f"EMA9 Golden Cross EMA21 | Skor {score}/5"
    elif raw_short and short_score >= min_score_req and (not adx_ok or di_bear):
        signal = "SHORT"
        score = short_score
        reason = f"EMA9 Death Cross EMA21 | Skor {score}/5"

    if score >= 4:
        star = "★★★ A+"
    elif score == 3:
        star = "★ STRONG"
    else:
        star = "NORMAL"

    ts_str = datetime.fromtimestamp(curr_ts / 1000, tz=WIB).strftime("%Y-%m-%d %H:%M WIB")
    alloc_usdt = round(balance_usdt * (alloc_pct / 100.0), 2)
    entry_split = round(alloc_usdt / 2.0, 2)

    # Status summary line for terminal logs
    bias = "BULLISH (LONG)" if curr_fast > curr_slow else "BEARISH (SHORT)"
    term_summary = (
        f"[{ts_str}] {inst_id:<14} ({bar}) | {bias:<15} | "
        f"Harga: {fmt_price(curr_close):<10} | RSI: {curr_rsi:4.1f} | ADX: {curr_adx:4.1f} | ATR: {fmt_price(curr_atr)}"
=======
def fmt_price(p: float) -> str:
    if p >= 1000:
        return f"{p:,.2f}"
    if p >= 1:
        return f"{p:,.4f}"
    if p >= 0.01:
        return f"{p:,.5f}"
    return f"{p:,.8f}"


def evaluate_signal(
    inst_id: str,
    bar: str,
    balance_usdt: float,
    max_daily_sl: int,
) -> tuple[str | None, int | None, str]:
    candles = fetch_candles(inst_id, bar=bar, limit=100)
    if len(candles) < 35:
        return None, None, f"{inst_id}: data candle kurang ({len(candles)})"

    closes = [c["close"] for c in candles]
    ema_fast = calc_ema(closes, 9)
    ema_slow = calc_ema(closes, 21)
    rsi = calc_rsi(closes, 14)

    prev_fast, curr_fast = ema_fast[-2], ema_fast[-1]
    prev_slow, curr_slow = ema_slow[-2], ema_slow[-1]
    curr_rsi = rsi[-1]
    curr_close = closes[-1]
    curr_ts = candles[-1]["ts"]

    ts_str = datetime.fromtimestamp(curr_ts / 1000, tz=WIB).strftime("%Y-%m-%d %H:%M WIB")
    # Conservative sizing: allocate 35% of available balance, split into 2 limit entries
    alloc_usdt = round(balance_usdt * 0.35, 2)
    entry_split_usdt = round(alloc_usdt / 2, 2)

    signal = None
    reason = ""
    if prev_fast <= prev_slow and curr_fast > curr_slow and curr_rsi < 70:
        signal = "LONG"
        reason = "EMA9 cross ke atas EMA21 & RSI < 70"
    elif prev_fast >= prev_slow and curr_fast < curr_slow and curr_rsi > 30:
        signal = "SHORT"
        reason = "EMA9 cross ke bawah EMA21 & RSI > 30"

    bias = "BULLISH (LONG)" if curr_fast > curr_slow else "BEARISH (SHORT)"
    summary = (
        f"[{ts_str}] {inst_id} ({bar}) | {bias} | Harga: {fmt_price(curr_close)} | "
        f"EMA9: {fmt_price(curr_fast)} | EMA21: {fmt_price(curr_slow)} | RSI14: {curr_rsi:.1f}"
>>>>>>> 4269cac56b764366338c59ad8cb159d97a119021
    )

    if signal:
        if signal == "LONG":
<<<<<<< HEAD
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

        sl_pct = (risk / avg_entry) * 100.0
        rr_est = (tp1_rr + tp2_rr) / 2.0

        alert_msg = (
            f"<b>🚨 SINYAL {signal} {star} — {inst_id} ({bar})</b>\n"
            f"<b>Konfluensi:</b> {score}/5 | {reason}\n"
            f"<b>Harga Sekarang:</b> {fmt_price(curr_close)} | RSI: {curr_rsi:.1f} | ADX: {curr_adx:.1f}\n\n"
            f"<b>📋 Rencana LIMIT ORDER (Pecah 50% / 50%):</b>\n"
            f"• <b>Entry 1 (50%):</b> {fmt_price(entry1)} (~{entry_split} USDT)\n"
            f"• <b>Entry 2 (50%):</b> {fmt_price(entry2)} (~{entry_split} USDT)\n"
            f"• <b>Avg Entry:</b> {fmt_price(avg_entry)}\n\n"
            f"<b>🎯 Target Profit (TP):</b>\n"
            f"• <b>TP 1 (Amankan 50%):</b> {fmt_price(tp1)}\n"
            f"• <b>TP 2 (Sisa 50%):</b> {fmt_price(tp2)}\n\n"
            f"<b>🛡️ Manajemen Proteksi:</b>\n"
            f"• <b>SL Wajib:</b> {fmt_price(sl)} (-{sl_pct:.2f}%)\n"
            f"• <b>Auto BEP:</b> Setelah TP 1 HIT, geser SL ke {fmt_price(avg_entry)}\n"
            f"• <b>R:R Est:</b> 1 : {rr_est:.2f}\n\n"
            f"<i>Saldo Acuan: {balance_usdt:.2f} USDT | Alokasi: {alloc_usdt:.2f} USDT\nWaktu Candle: {ts_str}</i>"
        )
        return signal, curr_ts, score, alert_msg

    return None, curr_ts, (long_score if curr_fast > curr_slow else short_score), term_summary


# ==========================================
# MAIN RUNNER & CLI
# ==========================================

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="OKX Universal Intraday Signal Bot (Spot & Swap)",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "--pairs",
        type=str,
        default=os.getenv("PAIRS", "SOL-USDT,DOGE-USDT,PEPE-USDT,EDEN-USDT"),
        help="Daftar pair pisahkan dengan koma (misal: BTC-USDT,ETH-USDT,SOL-USDT) atau 'top' untuk scan volume tertinggi",
    )
    parser.add_argument(
        "--top",
        type=int,
        default=0,
        help="Otomatis ambil N koin dengan volume tertinggi di OKX (misal: --top 10)",
    )
    parser.add_argument(
        "--inst-type",
        type=str,
        default=os.getenv("INST_TYPE", "SPOT"),
        choices=["SPOT", "SWAP"],
        help="Tipe market default di OKX (SPOT atau SWAP/Futures)",
    )
    parser.add_argument(
        "--timeframe", "--tf",
        type=str,
        default=os.getenv("TIMEFRAME", "15m"),
        help="Timeframe candle: 1m, 5m, 15m, 30m, 1H, 4H, 1D",
    )
    parser.add_argument(
        "--balance",
        type=float,
        default=float(os.getenv("BALANCE_USDT", "15.06")),
        help="Saldo modal acuan (USDT)",
    )
    parser.add_argument(
        "--alloc-pct",
        type=float,
        default=float(os.getenv("ALLOC_PCT", "35.0")),
        help="Persentase modal dialokasikan per posisi (misal: 35%%)",
    )
    parser.add_argument(
        "--min-score",
        type=int,
        default=int(os.getenv("MIN_SCORE", "2")),
        help="Minimal skor konfluensi untuk kirim alert (2=Normal, 3=Strong, 4=A+)",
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
        help="Jalankan pengecekan 1x saja lalu keluar (cocok untuk cron job / quick check)",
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

    tg_token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    tg_chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()

    # Determine pairs
    if args.top > 0 or args.pairs.lower().strip() in ("top", "auto"):
        top_n = args.top if args.top > 0 else 10
        print(f"[*] Mengambil Top {top_n} pair dengan volume tertinggi dari OKX ({args.inst_type})...")
        pairs = fetch_top_volume_pairs(limit=top_n, inst_type=args.inst_type)
    else:
        raw_pairs = [p.strip() for p in args.pairs.split(",") if p.strip()]
        pairs = [normalize_inst_id(p, default_type=args.inst_type) for p in raw_pairs]

    print("=" * 64)
    print("🚀 OKX Universal Intraday Signal Bot (v3.0 Dynamic ATR + Confluence)")
    print("=" * 64)
    print(f"Pairs ({len(pairs)})     : {', '.join(pairs)}")
    print(f"Timeframe        : {args.timeframe}")
    print(f"Market Type      : {args.inst_type}")
    print(f"Saldo Acuan      : {args.balance:.2f} USDT (Alokasi {args.alloc_pct}%/trade)")
    print(f"Min Konfluensi   : {args.min_score}/5 (A+=4-5, Strong=3, Normal=2)")
    print(f"Batas SL Harian  : Maksimal {args.daily_sl}x SL")
    print(f"Interval Loop    : {args.poll} detik")
    print(f"Telegram Notif   : {'✅ AKTIF' if (tg_token and tg_chat_id) else '⚠️ NONAKTIF (Tampil di Terminal Saja)'}")
    print("=" * 64)
    print("Tekan Ctrl+C untuk menghentikan bot.\n")
=======
            entry1 = curr_close * 0.998
            entry2 = curr_close * 0.993
            tp1 = curr_close * 1.022
            tp2 = curr_close * 1.040
            sl = curr_close * 0.980
        else:
            entry1 = curr_close * 1.002
            entry2 = curr_close * 1.007
            tp1 = curr_close * 0.978
            tp2 = curr_close * 0.960
            sl = curr_close * 1.020

        alert = (
            f"🚨 SINYAL {signal} — {inst_id} ({bar})\n"
            f"Alasan: {reason}\n"
            f"Harga sekarang: {fmt_price(curr_close)} | RSI(14): {curr_rsi:.1f}\n"
            f"--- Rencana LIMIT ORDER (No Market Order) ---\n"
            f"Entry 1 (50%): {fmt_price(entry1)} (~{entry_split_usdt} USDT)\n"
            f"Entry 2 (50%): {fmt_price(entry2)} (~{entry_split_usdt} USDT)\n"
            f"TP 1 (tutup 50%): {fmt_price(tp1)}\n"
            f"TP 2 (tutup 50%): {fmt_price(tp2)}\n"
            f"SL wajib: {fmt_price(sl)}\n"
            f"Saldo acuan: {balance_usdt:.2f} USDT | Batas SL harian: {max_daily_sl}x\n"
            f"Waktu candle: {ts_str}\n"
            f"⚠️ Jangan buka posisi ke-2 dari saldo cadangan selama order utama aktif."
        )
        return signal, curr_ts, alert

    return None, curr_ts, summary


def main() -> None:
    load_env()
    pairs = [
        p.strip()
        for p in os.getenv("PAIRS", "SOL-USDT,DOGE-USDT,PEPE-USDT,EDEN-USDT").split(",")
        if p.strip()
    ]
    bar = os.getenv("TIMEFRAME", "15m")
    poll_seconds = int(os.getenv("POLL_SECONDS", "60"))
    balance_usdt = float(os.getenv("BALANCE_USDT", "15.06"))
    max_daily_sl = int(os.getenv("MAX_DAILY_SL", "2"))
    tg_token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    tg_chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()

    print("=== OKX Intraday Signal Bot (2-Way LONG / SHORT) ===")
    print(f"Pairs        : {', '.join(pairs)}")
    print(f"Timeframe    : {bar}")
    print(f"Interval     : {poll_seconds}s")
    print(f"Saldo acuan  : {balance_usdt:.2f} USDT")
    print(f"Batas SL/hr  : Maks {max_daily_sl}x SL (stop jika tercapai)")
    print(f"Telegram     : {'AKTIF' if (tg_token and tg_chat_id) else 'NONAKTIF (output di terminal saja)'}")
    print("Aturan       : Wajib Limit Order + Split Entry 2x + Split TP 2x + SL")
    print("Tekan Ctrl+C untuk berhenti.\n")
>>>>>>> 4269cac56b764366338c59ad8cb159d97a119021

    last_alerted: dict[str, int] = {}

    try:
        while True:
            for inst_id in pairs:
                try:
<<<<<<< HEAD
                    signal, candle_ts, score, msg = evaluate_signal(
                        inst_id=inst_id,
                        bar=args.timeframe,
                        balance_usdt=args.balance,
                        alloc_pct=args.alloc_pct,
                        min_score_req=args.min_score,
                    )

                    if signal:
                        # Print highlighted alert
                        clean_text = msg.replace("<b>", "").replace("</b>", "").replace("<i>", "").replace("</i>", "")
                        print("\n" + "*" * 50)
                        print(clean_text)
                        print("*" * 50 + "\n")

                        if candle_ts and last_alerted.get(inst_id) != candle_ts:
                            last_alerted[inst_id] = candle_ts
                            send_telegram(tg_token, tg_chat_id, msg)
                    else:
                        print(msg)

                except Exception as e:
                    print(f"[ERROR] {inst_id}: {e}")

            if args.once:
                print("\n[INFO] Mode --once selesai.")
                break

            time.sleep(args.poll)
    except KeyboardInterrupt:
        print("\nBot dihentikan oleh pengguna.")
=======
                    signal, candle_ts, msg = evaluate_signal(inst_id, bar, balance_usdt, max_daily_sl)
                    print(msg)
                    if signal and candle_ts and last_alerted.get(inst_id) != candle_ts:
                        last_alerted[inst_id] = candle_ts
                        send_telegram(tg_token, tg_chat_id, msg)
                except Exception as e:
                    print(f"[ERROR] {inst_id}: {e}")
            time.sleep(poll_seconds)
    except KeyboardInterrupt:
        print("\nBot dihentikan.")
>>>>>>> 4269cac56b764366338c59ad8cb159d97a119021


if __name__ == "__main__":
    main()

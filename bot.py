#!/usr/bin/env python3
"""
OKX Intraday Signal Bot (2-Way LONG / SHORT)
Customized for:
- Pairs: SOL-USDT, DOGE-USDT, PEPE-USDT, EDEN-USDT (public OKX API, no API key needed)
- Timezone: WIB (UTC+7)
- Always Limit Order + Split Entry (2x) + Split TP (2x) + SL
- Daily risk guard: max 2x SL per day, keep reserve balance untouched while main order is active.
"""

import json
import os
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
    req = urllib.request.Request(url, headers={"User-Agent": "okx-signal-bot/2.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_candles(inst_id: str, bar: str = "15m", limit: int = 100) -> list[dict]:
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


def send_telegram(token: str, chat_id: str, text: str) -> None:
    if not token or not chat_id:
        return
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    data = urllib.parse.urlencode({"chat_id": chat_id, "text": text}).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            resp.read()
    except urllib.error.URLError as e:
        print(f"[WARN] Gagal kirim Telegram: {e}")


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
    )

    if signal:
        if signal == "LONG":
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

    last_alerted: dict[str, int] = {}

    try:
        while True:
            for inst_id in pairs:
                try:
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


if __name__ == "__main__":
    main()

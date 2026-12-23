#!/usr/bin/env python3
"""
OKX Public Signal Bot
Monitors spot pairs via OKX public REST API (no API key required).
Strategy: EMA(9) / EMA(21) crossover filtered by RSI(14).
Optionally sends alerts to Telegram if TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID are set.
"""

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

OKX_BASE_URL = "https://www.okx.com"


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
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            os.environ.setdefault(key, val)


def fetch_json(url: str, timeout: int = 10) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "okx-signal-bot/1.0"})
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
    candles = []
    for row in raw:
        # [ts, o, h, l, c, vol, volCcy, volCcyQuote, confirm]
        candles.append(
            {
                "ts": int(row[0]),
                "open": float(row[1]),
                "high": float(row[2]),
                "low": float(row[3]),
                "close": float(row[4]),
                "vol": float(row[5]),
                "confirm": row[8] == "1",
            }
        )
    # OKX returns newest first; reverse to oldest first
    candles.reverse()
    return [c for c in candles if c["confirm"]]


def calc_ema(values: list[float], period: int) -> list[float]:
    if len(values) < period:
        return []
    k = 2.0 / (period + 1)
    ema = [sum(values[:period]) / period]
    for price in values[period:]:
        ema.append(price * k + ema[-1] * (1 - k))
    # Pad front with None so indices align with values
    return [None] * (period - 1) + ema  # type: ignore[list-item]


def calc_rsi(values: list[float], period: int = 14) -> list[float]:
    if len(values) <= period:
        return []
    gains = []
    losses = []
    for i in range(1, period + 1):
        delta = values[i] - values[i - 1]
        gains.append(max(delta, 0.0))
        losses.append(max(-delta, 0.0))

    avg_gain = sum(gains) / period
    avg_loss = sum(losses) / period

    rsi_list: list[float] = [None] * period  # type: ignore[list-item]
    if avg_loss == 0:
        rsi_list.append(100.0)
    else:
        rs = avg_gain / avg_loss
        rsi_list.append(100.0 - (100.0 / (1.0 + rs)))

    for i in range(period + 1, len(values)):
        delta = values[i] - values[i - 1]
        gain = max(delta, 0.0)
        loss = max(-delta, 0.0)
        avg_gain = (avg_gain * (period - 1) + gain) / period
        avg_loss = (avg_loss * (period - 1) + loss) / period
        if avg_loss == 0:
            rsi_list.append(100.0)
        else:
            rs = avg_gain / avg_loss
            rsi_list.append(100.0 - (100.0 / (1.0 + rs)))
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


def evaluate_signal(inst_id: str, bar: str, capital_idr: float, usdt_idr: float) -> tuple[str | None, int | None, str]:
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

    ts_str = datetime.fromtimestamp(curr_ts / 1000, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    capital_usdt = capital_idr / usdt_idr
    # Conservative spot sizing: max 50% per trade, stop loss reference ~2%
    suggested_usdt = round(capital_usdt * 0.5, 2)

    signal = None
    reason = ""
    if prev_fast <= prev_slow and curr_fast > curr_slow and curr_rsi < 70:
        signal = "BUY"
        reason = "EMA9 cross ke atas EMA21 & RSI belum overbought"
    elif prev_fast >= prev_slow and curr_fast < curr_slow and curr_rsi > 30:
        signal = "SELL"
        reason = "EMA9 cross ke bawah EMA21 & RSI belum oversold"

    summary = (
        f"[{ts_str}] {inst_id} ({bar}) | Price: {curr_close:.6g} | "
        f"EMA9: {curr_fast:.6g} | EMA21: {curr_slow:.6g} | RSI14: {curr_rsi:.1f}"
    )

    if signal:
        sl_price = curr_close * (0.98 if signal == "BUY" else 1.02)
        tp_price = curr_close * (1.04 if signal == "BUY" else 0.96)
        alert = (
            f"🚨 SINYAL {signal} — {inst_id} ({bar})\n"
            f"Alasan: {reason}\n"
            f"Harga: {curr_close:.6g} USDT\n"
            f"RSI(14): {curr_rsi:.1f}\n"
            f"Ref TP (~4%): {tp_price:.6g}\n"
            f"Ref SL (~2%): {sl_price:.6g}\n"
            f"Saran ukuran posisi (50% modal): ~{suggested_usdt} USDT\n"
            f"Waktu candle: {ts_str}\n"
            f"⚠️ Bukan saran finansial. Cek ulang sebelum entry."
        )
        return signal, curr_ts, alert

    return None, curr_ts, summary


def main() -> None:
    load_env()
    pairs = [p.strip() for p in os.getenv("PAIRS", "BTC-USDT,ETH-USDT,SOL-USDT").split(",") if p.strip()]
    bar = os.getenv("TIMEFRAME", "15m")
    poll_seconds = int(os.getenv("POLL_SECONDS", "60"))
    capital_idr = float(os.getenv("CAPITAL_IDR", "300000"))
    usdt_idr = float(os.getenv("USDT_IDR", "16000"))
    tg_token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    tg_chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()

    print(f"=== OKX Signal Bot ===")
    print(f"Pairs     : {', '.join(pairs)}")
    print(f"Timeframe : {bar}")
    print(f"Interval  : {poll_seconds}s")
    print(f"Modal     : Rp {capital_idr:,.0f} (~{capital_idr / usdt_idr:.2f} USDT)")
    print(f"Telegram  : {'AKTIF' if (tg_token and tg_chat_id) else 'NONAKTIF (output di terminal saja)'}")
    print("Tekan Ctrl+C untuk berhenti.\n")

    last_alerted: dict[str, int] = {}

    try:
        while True:
            for inst_id in pairs:
                try:
                    signal, candle_ts, msg = evaluate_signal(inst_id, bar, capital_idr, usdt_idr)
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

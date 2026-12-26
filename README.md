# OKX Universal Signal Bot & DegenView System (v3.1 ULTRA)

Sistem sinyal trading **Universal 2-Arah (`LONG` / `SHORT`)** yang membaca data publik **OKX** (tanpa perlu API Key) dan sudah disinkronkan dengan indikator **Pine Script v6 (`v3.1 ULTRA`)** berbasis **Dynamic ATR(14), MTF EMA 200 & Skor Konfluensi (0–7)**.

Default **`bot.py` & `.env.example`** berjalan dalam **mode universal** (`PAIRS=top`, tanpa default modal, `BALANCE_USDT=0`, berbasis `%` & `ROE%` dengan leverage `10x`), **pecah Entry 50% / 50%** mengikuti rekomendasi Pine Editor (`E1: 0.25x ATR`, `E2: 1.50x ATR`, `SL: 1.50x ATR`, `TP1: 1.20 R:R`, `TP2: 2.20 R:R`). Jika ingin estimasi nominal USD, cukup isi `BALANCE_USDT` / `--balance` sendiri.

---

## Komponen Proyek

1. **`bot.py`** — Engine sinyal Python `v3.1 ULTRA` (Zero Dependencies / Standard Library only):
   - Mengambil hingga **300 candle** (memperbaiki bug lama `EMA 200` yang sebelumnya *fallback* ke `EMA 21`).
   - Menghitung **Skor Konfluensi `0–7`** (sinkron dengan Pine `v3.1 ULTRA`):
     - `EMA 200` Trend Besar (LTF)
     - `MTF EMA 200` Konfirmasi Timeframe Besar (default `1H`)
     - `EMA Stack` (`EMA 9 > EMA 21 > EMA 50` / sebaliknya)
     - `ADX(14) >= 18` + `DMI` (**wajib aktif**, anti-sideways)
     - `VWAP`
     - `MACD (12, 26, 9)` Momentum & Histogram
     - `RVOL >= 1.15x` vs `Volume SMA(20)`
   - Filter volatilitas minimum (`ATR% >= 0.35%`) dan **Cooldown Anti-Spam** (`5 candle`).
   - Kalkulator posisi **Futures 10x** + **pecah Entry 50%/50%** + **estimasi fee round-trip OKX** + **status target `$2` bersih** + peringatan jarak likuidasi.

2. **`okx_ema_rsi_signal.pine`** — Indikator TradingView **Pine Script v6 (`v3.2 ULTRA`)**:
   - Anti-*repaint* (`barstate.isconfirmed`), MTF EMA 200, filter volatilitas `ATR% >= 0.35%`.
   - Kalkulator **opsional** (default `balanceUsdt = 0` → mode universal `% / ROE`; isi saldo USDT jika ingin estimasi nominal `$`, fee round-trip `0.07%`, dan peringatan jarak likuidasi).
   - Auto BEP tracker (geser SL ke Avg Entry setelah `TP 1 HIT`).
   - Toggle **Countdown Funding Rate** & **Alert JSON Webhook** (`v3.2`).

3. **`index.html`** — Web Dashboard Ringan:
   - Ketik atau pilih pair apa saja (Spot maupun SWAP) dengan kalkulasi `EMA 9/21/200`, `RSI(14)`, dan `ATR(14)` langsung di browser.

---

## Cara Menjalankan `bot.py`

### 1. Setup Konfigurasi (Opsional untuk Telegram & Default)
Salin `.env.example` menjadi `.env`:
```bash
cp .env.example .env
```
Jika ingin notifikasi Telegram, isi `TELEGRAM_BOT_TOKEN` dan `TELEGRAM_CHAT_ID`.

### 2. Jalankan Bot (Tanpa perlu `pip install`)

- **Default Futures 10x (modal \$9.30 ≈ Rp 150rb, pecah 2 entry Pine v3.1):**
  ```bash
  python bot.py
  ```

- **Scan Top 10 pair Futures volume tertinggi (filter ketat `min-score 5`):**
  ```bash
  python bot.py --top 10 --inst-type SWAP --tf 15m --htf 1H --min-score 5
  ```

- **Hanya tampilkan sinyal yang estimasi TP1+TP2 bersihnya ≥ \$2.00:**
  ```bash
  python bot.py --top 10 --require-min-profit --min-profit-usd 2.0
  ```

- **Cek cepat 1x saja (`--once`):**
  ```bash
  python bot.py --pairs SOL,DOGE,PEPE --leverage 10 --once
  ```

---

## Cara Membaca Sinyal & Aturan Disiplin
- **`★★★ A+` (Skor `6/7`–`7/7`):** Setup prioritas utama.
- **`★ STRONG` (Skor `4/7`–`5/7`):** Setup kuat — gunakan Limit Order 2 entry + disiplin BEP.
- **Eksekusi Wajib:** Pecah **Entry 1 (50% @ `0.25x ATR`)** dan **Entry 2 (50% @ `1.50x ATR`)** dengan **Isolated Margin**. Setelah `TP 1 HIT` (amankan 50%), geser SL ke **BEP (Avg Entry)**.
- **Catatan Profit \$2:** Jika hanya Entry 1 yang terisi, ukuran posisi dan profit otomatis setengahnya. Dengan modal Rp 150rb (`~$9.30`), mengejar \$2 secara bertahap lewat beberapa trade `A+` jauh lebih aman daripada memaksa 1 posisi full margin.
- **Batas Rugi Harian:** Maksimal **2x kena SL/hari** — jika tercapai, berhenti dulu.

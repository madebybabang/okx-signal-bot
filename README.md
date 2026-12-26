# OKX Universal Signal Bot & DegenView System (v3.3 ULTRA)

Sistem sinyal trading **Universal 2-Arah (`LONG` / `SHORT`) & Tanpa Batasan Koin** yang membaca data publik **OKX** (tanpa perlu API Key) dan sudah disinkronkan dengan indikator **Pine Script v6 (`v3.3 ULTRA`)** berbasis **Dynamic ATR(14), MTF EMA 200 & Skor Konfluensi (0–7)**.

Default **`bot.py` & `.env.example`** berjalan dalam **mode universal tanpa batas koin** (`PAIRS=all`, `TOP_N=0`, tanpa default modal, `BALANCE_USDT=0`, berbasis `%` & `ROE%`), **pecah Entry 50% / 50%** (`E1: 0.25x ATR`, `E2: 1.50x ATR`, `SL: 1.50x ATR`, `TP1: 1.20 R:R`, `TP2: 2.20 R:R`). Jika ingin estimasi nominal USD, cukup isi `BALANCE_USDT` / `--balance` sendiri.

---

## Komponen Proyek

1. **`bot.py`** — Engine sinyal Python `v3.2 ULTRA` (Zero Dependencies / Standard Library only):
   - **Tanpa Batas Koin (`--pairs all`)**: Otomatis mengambil seluruh pair aktif di OKX (`SWAP`, `SPOT`, atau `--inst-type ALL`), dengan filter quote fleksibel (`--quote USDT`, `USDC`, atau `ALL`) dan auto-refresh daftar koin setiap `--refresh-mins 15` menit.
   - **Parallel + Rate-Limiter (`--workers 6`)**: Scan ratusan pair sekaligus dengan pembatas kecepatan API OKX (`~9 req/s` + retry `429`) dan ringkasan siklus yang rapi (gunakan `--verbose` untuk melihat status `WAIT` tiap koin).
   - Mengambil hingga **300 candle** agar `EMA 200` dan `MTF EMA 200` akurat.
   - Menghitung **Skor Konfluensi `0–7`** (sinkron dengan Pine `v3.3 ULTRA`):
     - `EMA 200` Trend Besar (LTF)
     - `MTF EMA 200` Konfirmasi Timeframe Besar (default `1H`)
     - `EMA Stack` (`EMA 9 > EMA 21 > EMA 50` / sebaliknya)
     - `ADX(14) >= 18` + `DMI` (**wajib aktif**, anti-sideways)
     - `VWAP`
     - `MACD (12, 26, 9)` Momentum & Histogram
     - `RVOL >= 1.15x` vs `Volume SMA(20)`
   - Cooldown Anti-Spam (`5 candle`), kalkulator posisi Futures/Spot otomatis per pair (`1x` untuk Spot, `--leverage` untuk Swap), estimasi fee round-trip OKX, status target profit opsional, dan peringatan jarak likuidasi.

2. **`okx_ema_rsi_signal.pine`** — Indikator TradingView **Pine Script v6 (`v3.3 ULTRA`)**:
   - Anti-*repaint* (`barstate.isconfirmed`), MTF EMA 200 (1 tuple `request.security` + auto-guard jika TF chart >= HTF), dan guard koin baru (< 200 bar) / Daily VWAP.
   - Kalkulator **opsional** (default `balanceUsdt = 0` → mode universal `% / ROE`; isi saldo USDT jika ingin estimasi nominal `$`, fee round-trip `0.07%`, dan peringatan jarak likuidasi).
   - Auto BEP tracker (geser SL ke Avg Entry setelah `TP 1 HIT`).
   - Countdown Funding Rate & Alert JSON Webhook (`format.mintick` untuk akurasi micro-cap + alert `"action":"TP1_BEP"`).

3. **`index.html`** — Web Dashboard Ringan:
   - Autocomplete **seluruh pair aktif OKX** (`SWAP` + `SPOT`) langsung dari API publik OKX.
   - Mengambil **300 candle** untuk kalkulasi `EMA 9/21/200`, `RSI(14)`, dan `ATR(14)` langsung di browser, dengan mode default universal (`Modal = 0` / `% & ROE`).

---

## Cara Menjalankan `bot.py`

### 1. Setup Konfigurasi (Opsional untuk Telegram & Default)
Salin `.env.example` menjadi `.env`:
```bash
cp .env.example .env
```
Jika ingin notifikasi Telegram, isi `TELEGRAM_BOT_TOKEN` dan `TELEGRAM_CHAT_ID`.

### 2. Jalankan Bot (Tanpa perlu `pip install`)

- **Default Universal (Scan SEMUA koin Futures `SWAP` aktif di OKX):**
  ```bash
  python3 bot.py
  ```

- **Scan SEMUA koin Futures + Spot sekaligus (`--inst-type ALL --quote ALL`):**
  ```bash
  python3 bot.py --pairs all --inst-type ALL --quote ALL --tf 15m --htf 1H --min-score 5
  ```

- **Scan Top 15 pair volume tertinggi saja:**
  ```bash
  python3 bot.py --pairs top --top 15 --inst-type SWAP
  ```

- **Cek cepat 1x saja (`--once`) untuk koin tertentu:**
  ```bash
  python3 bot.py --pairs SOL,DOGE,PEPE --leverage 10 --once
  ```

- **Filter sinyal dengan estimasi profit bersih minimal ≥ \$2.00 (jika `--balance` diisi):**
  ```bash
  python3 bot.py --balance 20 --require-min-profit --min-profit-usd 2.0 --once
  ```

---

## Cara Membaca Sinyal & Aturan Disiplin
- **`★★★ A+` (Skor `6/7`–`7/7`):** Setup prioritas utama.
- **`★ STRONG` (Skor `4/7`–`5/7`):** Setup kuat — gunakan Limit Order 2 entry + disiplin BEP.
- **Eksekusi Wajib:** Pecah **Entry 1 (50% @ `0.25x ATR`)** dan **Entry 2 (50% @ `1.50x ATR`)** dengan **Isolated Margin**. Setelah `TP 1 HIT` (amankan 50%), geser SL ke **BEP (Avg Entry)**.
- **Batas Rugi Harian:** Maksimal **2x kena SL/hari** — jika tercapai, berhenti dulu.

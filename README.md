# OKX Universal Signal Bot & DegenView System (v3.0)

Sistem sinyal trading **Universal 2-Arah (`LONG` / `SHORT`)** yang membaca data publik **OKX** (tanpa perlu API Key) dan dilengkapi indikator **Pine Script v6** serta **Web Dashboard** berbasis **Dynamic ATR(14) & Skor Konfluensi (0–5)**.

Bisa digunakan secara universal untuk:
- **Koin / Pair apa saja** (dari BTC hingga micro-cap meme coin seperti PEPE, baik **Spot** maupun **Perpetual Futures / SWAP**).
- **Semua Timeframe** (`1m`, `5m`, `15m`, `30m`, `1H`, `4H`, `1D`).
- **Semua Aset di TradingView** (Crypto, Forex, Gold/XAU, Saham, Indeks).

---

## Komponen Proyek

1. **`bot.py`** — Engine sinyal Python (Zero Dependencies / Standard Library only):
   - Menghitung **EMA (9, 21, 50, 200)**, **RSI(14)**, **ADX(14) + DMI**, **MACD**, **VWAP**, dan **Volume SMA(20)**.
   - Menghitung **Skor Konfluensi `0–5`** dan peringkat bintang (`★★★ A+`, `★ STRONG`, `NORMAL`).
   - Menggunakan **Dynamic ATR(14) + Swing High/Low** untuk kalkulasi presisi `Entry 1 (50%)`, `Entry 2 (50%)`, `TP 1 (50%)`, `TP 2 (50%)`, `SL Wajib`, dan instruksi **Auto BEP**.
   - Mendukung mode scan otomatis **Top Volume Pairs** (`--top N`), custom pairs (`--pairs`), Spot/Swap (`--inst-type`), dan notifikasi **Telegram**.

2. **`okx_ema_rsi_signal.pine`** — Indikator TradingView **Pine Script v6**:
   - Anti-*repaint* (`barstate.isconfirmed`).
   - Auto BEP tracker (geser SL ke Avg Entry setelah `TP 1 HIT`).
   - Toggle **Countdown Funding Rate** (bisa dimatikan jika dipakai untuk Spot/Forex/Saham).
   - Mendukung **Alert JSON Webhook** universal untuk integrasi bot eksternal.

3. **`index.html`** — Web Dashboard Ringan:
   - Ketik atau pilih pair apa saja (Spot maupun SWAP).
   - Kalkulasi **Dynamic ATR(14)**, **EMA 9/21/200**, dan **RSI(14)** langsung di browser.
   - Kalkulator posisi dinamis (50% / 50% split entry) sesuai modal USDT.

---

## Cara Menjalankan `bot.py`

### 1. Setup Konfigurasi (Opsional untuk Telegram & Default)
Salin `.env.example` menjadi `.env`:
```bash
cp .env.example .env
```
Jika ingin notifikasi Telegram:
- Buat bot di `@BotFather` lalu salin token ke `TELEGRAM_BOT_TOKEN`.
- Cek `chat_id` lewat `@userinfobot` lalu isi ke `TELEGRAM_CHAT_ID`.

### 2. Jalankan Bot (Tanpa perlu `pip install`)

- **Menjalankan dengan konfigurasi `.env`:**
  ```bash
  python bot.py
  ```

- **Menentukan pair bebas & timeframe secara langsung (CLI):**
  ```bash
  python bot.py --pairs BTC-USDT,ETH-USDT,SOL-USDT --tf 15m --balance 50
  ```

- **Scan otomatis Top 10 koin volume tertinggi di OKX Futures (SWAP):**
  ```bash
  python bot.py --top 10 --inst-type SWAP --tf 15m --min-score 3
  ```

- **Cek cepat 1x saja (`--once`):**
  ```bash
  python bot.py --pairs SOL,DOGE,PEPE --once
  ```

---

## Cara Membaca Sinyal & Aturan Disiplin
- **`★★★` (Skor `4/5`–`5/5`):** Setup A+ (prioritas utama entry).
- **`★` (Skor `3/5`):** Setup kuat — boleh entry dengan Limit Order + disiplin BEP.
- **Tanpa Bintang (`2/5`):** Setup normal — lebih aman *skip* atau tunggu konfirmasi tambahan.
- **Eksekusi Wajib:** Selalu gunakan **Limit Order** (pecah Entry 50% / 50% & TP 50% / 50%). Setelah `TP 1 HIT`, geser SL ke **BEP (Avg Entry)**.
- **Batas Rugi Harian:** Maksimal **2x kena SL/hari** — jika tercapai, berhenti dulu.
- **Saldo Cadangan:** Jangan buka posisi kedua selama order utama masih aktif.

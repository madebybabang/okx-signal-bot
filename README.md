# OKX Signal Bot (Modal 300rb Friendly)

Bot sinyal crypto ringan berbasis Python yang membaca data harga publik dari **OKX** (tanpa perlu API key, tanpa risiko akses ke dana lu).

## Strategi
- **Indikator:** EMA(9) & EMA(21) crossover + filter RSI(14)
- **BUY:** EMA9 memotong ke atas EMA21 dan RSI < 70
- **SELL:** EMA9 memotong ke bawah EMA21 dan RSI > 30
- **Referensi Risiko:** TP ~4% dan SL ~2% (rasio 1:2) — hanya sebagai acuan awal.

## Cara Menjalankan
1. Salin konfigurasi:
   ```bash
   cp .env.example .env
   ```
2. (Opsional) Jika mau notifikasi ke Telegram:
   - Chat `@BotFather` di Telegram → buat bot → copy token ke `TELEGRAM_BOT_TOKEN`.
   - Kirim pesan ke bot lu, lalu cek `chat_id` (misal lewat `@userinfobot`) → isi ke `TELEGRAM_CHAT_ID`.
3. Jalankan bot (tanpa perlu `pip install`):
   ```bash
   python3 bot.py
   ```

## Catatan Penting untuk Modal Rp 300.000 (~$18–19 USDT)
- **Main Spot saja dulu**, hindari futures/leverage tinggi karena modal kecil sangat cepat habis kena likuidasi dan fee.
- **Jangan terlalu sering entry** di timeframe kecil (`1m`/`5m`) supaya profit tidak habis di fee trading. Timeframe `15m`–`1H` jauh lebih aman.
- **Cek minimum order size** di OKX untuk tiap koin sebelum entry.
- Selalu uji strategi dan disiplin pakai Stop Loss.

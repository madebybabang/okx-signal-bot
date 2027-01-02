use std::collections::HashMap;
use std::sync::Arc;
use std::time::{Duration, Instant};

use futures::future::join_all;
use tokio::sync::Mutex;

use crate::exchange::{BinanceExchange, BybitExchange, ExchangeClient, OkxExchange};
use crate::indicators::{
    build_trade_plan, calc_atr, calc_dmi_adx, calc_ema, calc_macd, calc_rsi, calc_rvol, calc_vwap,
    score_confluence,
};
use crate::models::{Candle, Direction, Exchange, IndicatorSnapshot, MtfRow, Signal};
use crate::telegram::{format_signal, TelegramClient};

/// Timeframe Multi-Timeframe (MTF) yang dianalisis.
pub const MTF_TIMEFRAMES: [&str; 4] = ["5m", "15m", "1h", "4h"];
pub const QUOTE_CCY: &str = "USDT";
pub const BOT_VERSION: &str = "3.8.0";
pub const DEFAULT_COOLDOWN_SECS: u64 = 30 * 60;

#[derive(Clone, Debug)]
pub struct ScannerConfig {
    pub symbols: Vec<String>,
    pub timeframe: String,
    pub interval_secs: u64,
    pub cooldown_secs: u64,
    pub candle_limit: usize,
    pub min_score: i32,
    pub adx_min: f64,
    pub rvol_min: f64,
    pub min_atr_pct: f64,
    pub use_vwap_filter: bool,
}

impl Default for ScannerConfig {
    fn default() -> Self {
        Self {
            symbols: vec!["BTC".to_string(), "ETH".to_string(), "SOL".to_string()],
            timeframe: "15m".to_string(),
            interval_secs: 60,
            cooldown_secs: DEFAULT_COOLDOWN_SECS,
            candle_limit: 250,
            min_score: 4,
            adx_min: 18.0,
            rvol_min: 1.15,
            min_atr_pct: 0.0,
            use_vwap_filter: false,
        }
    }
}

/// Cooldown anti-spam per `(exchange, symbol, direction)`.
#[derive(Clone, Default)]
pub struct Cooldown {
    seen: Arc<Mutex<HashMap<String, Instant>>>,
}

impl Cooldown {
    fn key(exchange: Exchange, symbol: &str, direction: Direction) -> String {
        format!("{:?}|{}|{}", exchange, symbol, direction)
    }

    /// `true` jika belum masuk cooldown; sekaligus mencatat waktu sinyal terakhir.
    pub async fn allow(
        &self,
        exchange: Exchange,
        symbol: &str,
        direction: Direction,
        window: Duration,
    ) -> bool {
        let key = Self::key(exchange, symbol, direction);
        let now = Instant::now();
        let mut seen = self.seen.lock().await;
        let allowed = match seen.get(&key) {
            Some(last) => now.duration_since(*last) >= window,
            None => true,
        };
        if allowed {
            seen.insert(key, now);
        }
        allowed
    }
}

/// Pemetaan timeframe ke format bar milik exchange.
pub fn tf_for_exchange(exchange: Exchange, timeframe: &str) -> String {
    match exchange {
        Exchange::Okx => match timeframe {
            "1h" | "1H" => "1H".to_string(),
            "2h" | "2H" => "2H".to_string(),
            "4h" | "4H" => "4H".to_string(),
            "1d" | "1D" => "1D".to_string(),
            other => other.to_string(),
        },
        _ => timeframe.to_string(),
    }
}

/// Normalisasi simbol (mis. `BTC`, `BTCUSDT`, `BTC-USDT`) ke format milik exchange.
pub fn symbol_for_exchange(exchange: Exchange, symbol: &str) -> String {
    let upper = symbol.trim().to_uppercase();
    let base = upper
        .replace("-USDT", "")
        .replace("/USDT", "")
        .replace("USDT", "");
    let base = if base.is_empty() { upper } else { base };

    match exchange {
        Exchange::Okx => format!("{}-{}", base, QUOTE_CCY),
        _ => format!("{}{}", base, QUOTE_CCY),
    }
}

/// Hitung snapshot indikator dari candle (nilai bar terakhir).
fn snapshot(candles: &[Candle]) -> Option<(IndicatorSnapshot, Option<f64>)> {
    if candles.len() < 30 {
        return None;
    }

    let closes: Vec<f64> = candles.iter().map(|c| c.close).collect();
    let volumes: Vec<f64> = candles.iter().map(|c| c.vol).collect();

    let ema9 = calc_ema(&closes, 9);
    let ema21 = calc_ema(&closes, 21);
    let ema50 = calc_ema(&closes, 50);
    let ema200 = calc_ema(&closes, 200);
    let rsi14 = calc_rsi(&closes, 14);
    let atr14 = calc_atr(candles, 14);
    let (di_plus, di_minus, adx14) = calc_dmi_adx(candles, 14);
    let (macd_line, signal_line, macd_hist) = calc_macd(&closes, 12, 26, 9);
    let rvol = calc_rvol(&volumes, 20);
    let vwap = calc_vwap(candles);

    let i = candles.len() - 1;
    let ind = IndicatorSnapshot {
        timestamp: candles[i].ts,
        close: closes[i],
        ema9: ema9[i],
        ema21: ema21[i],
        ema50: ema50[i],
        ema200: ema200[i],
        rsi14: rsi14[i],
        atr14: atr14[i],
        adx14: adx14[i],
        di_plus: di_plus[i],
        di_minus: di_minus[i],
        macd_line: macd_line[i],
        signal_line: signal_line[i],
        macd_hist: macd_hist[i],
        vwap,
        rvol: rvol[i].unwrap_or(0.0),
    };

    let prev_macd_hist = if i > 0 { macd_hist[i - 1] } else { None };
    Some((ind, prev_macd_hist))
}

/// Analisis MTF (5m, 15m, 1h, 4h) untuk satu simbol.
pub async fn analyze_mtf(client: &dyn ExchangeClient, symbol: &str, limit: usize) -> Vec<MtfRow> {
    let exchange = client.exchange();

    let futures = MTF_TIMEFRAMES.iter().map(|timeframe| {
        let bar = tf_for_exchange(exchange, timeframe);
        let label = (*timeframe).to_string();
        async move {
            let candles = client.fetch_candles(symbol, &bar, limit).await.ok()?;
            if candles.is_empty() {
                return None;
            }
            let closes: Vec<f64> = candles.iter().map(|c| c.close).collect();
            let ema200 = calc_ema(&closes, 200);
            let last = closes.len() - 1;
            let close = closes[last];
            let ema = ema200[last];
            Some(MtfRow {
                timeframe: label,
                close,
                ema200: ema,
                bullish: ema.map_or(false, |e| close > e),
            })
        }
    });

    join_all(futures).await.into_iter().flatten().collect()
}

pub struct Scanner {
    cfg: ScannerConfig,
    clients: Vec<Arc<dyn ExchangeClient>>,
    cooldown: Cooldown,
    state: crate::server::AppState,
    telegram: TelegramClient,
}

impl Scanner {
    pub fn new(cfg: ScannerConfig, state: crate::server::AppState, telegram: TelegramClient) -> Self {
        let clients: Vec<Arc<dyn ExchangeClient>> = vec![
            Arc::new(OkxExchange::new()),
            Arc::new(BybitExchange::new()),
            Arc::new(BinanceExchange::new(Exchange::BinanceFutures)),
            Arc::new(BinanceExchange::new(Exchange::BinanceSpot)),
        ];
        Self {
            cfg,
            clients,
            cooldown: Cooldown::default(),
            state,
            telegram,
        }
    }

    /// Analisis satu simbol pada satu exchange, mengembalikan `Signal` bila lolos filter.
    async fn analyze_symbol(&self, client: &dyn ExchangeClient, symbol: &str) -> Option<(Exchange, Signal)> {
        let exchange = client.exchange();
        let native_symbol = symbol_for_exchange(exchange, symbol);
        let bar = tf_for_exchange(exchange, &self.cfg.timeframe);

        let candles = client
            .fetch_candles(&native_symbol, &bar, self.cfg.candle_limit)
            .await
            .ok()?;
        let (ind, prev_macd_hist) = snapshot(&candles)?;

        let mtf = analyze_mtf(client, &native_symbol, self.cfg.candle_limit).await;
        if mtf.is_empty() {
            return None;
        }

        let bull = mtf.iter().filter(|row| row.bullish).count();
        let bear = mtf.len() - bull;
        let direction = if bull > bear {
            Direction::Long
        } else if bear > bull {
            Direction::Short
        } else {
            return None;
        };

        let atr = ind.atr14.unwrap_or(0.0);
        let atr_pct = if ind.close > 0.0 { (atr / ind.close) * 100.0 } else { 0.0 };

        let confluence = score_confluence(
            ind.close,
            ind.ema200,
            direction == Direction::Long,
            direction == Direction::Short,
            ind.ema9,
            ind.ema21,
            ind.ema50,
            ind.adx14,
            ind.di_plus,
            ind.di_minus,
            ind.vwap,
            ind.macd_line,
            ind.signal_line,
            ind.macd_hist,
            prev_macd_hist,
            ind.rvol,
            self.cfg.adx_min,
            self.cfg.rvol_min,
            atr_pct,
            self.cfg.min_atr_pct,
            direction,
        );

        if confluence.score < self.cfg.min_score || !confluence.adx_ok || !confluence.atr_ok {
            return None;
        }
        if !confluence.vol_strong {
            return None;
        }
        if self.cfg.use_vwap_filter
            && !(direction == Direction::Long && confluence.vwap_bull
                || direction == Direction::Short && confluence.vwap_bear)
        {
            return None;
        }

        let window = &candles[candles.len().saturating_sub(50)..];
        let swing_low = window.iter().map(|c| c.low).fold(f64::INFINITY, f64::min);
        let swing_high = window.iter().map(|c| c.high).fold(f64::NEG_INFINITY, f64::max);

        let plan = build_trade_plan(
            &native_symbol,
            &self.cfg.timeframe,
            direction,
            ind.close,
            atr,
            swing_low,
            swing_high,
        );

        let now = chrono::Utc::now();
        let wib = chrono::FixedOffset::east_opt(7 * 3600).unwrap();
        let opened_wib = now
            .with_timezone(&wib)
            .format("%Y-%m-%d %H:%M:%S WIB")
            .to_string();

        let signal = Signal {
            version: BOT_VERSION.to_string(),
            inst_id: native_symbol,
            bar: self.cfg.timeframe.clone(),
            htf_bar: MTF_TIMEFRAMES[MTF_TIMEFRAMES.len() - 1].to_string(),
            direction,
            score: confluence.score,
            price: ind.close,
            entry1: plan.entry1,
            entry2: plan.entry2,
            avg_entry: plan.avg_entry,
            sl: plan.sl,
            tp1: plan.tp1,
            tp2: plan.tp2,
            rsi: ind.rsi14.unwrap_or(0.0),
            adx: ind.adx14.unwrap_or(0.0),
            rvol: ind.rvol,
            atr_pct,
            funding_pct: None,
            oi_usd: None,
            opened_ts: now.timestamp_millis(),
            opened_wib,
            status: "OPEN".to_string(),
        };

        Some((exchange, signal))
    }

    /// Scan concurrent seluruh exchange x symbol, kirim ke broadcast & Telegram.
    pub async fn scan_once(&self) -> Vec<Signal> {
        let mut futures = Vec::new();
        for client in &self.clients {
            for symbol in &self.cfg.symbols {
                let client = Arc::clone(client);
                let symbol = symbol.clone();
                futures.push(async move { self.analyze_symbol(&*client, &symbol).await });
            }
        }

        let results = join_all(futures).await;
        let cooldown = Duration::from_secs(self.cfg.cooldown_secs);
        let mut emitted = Vec::new();

        for (exchange, signal) in results.into_iter().flatten() {
            let allowed = self
                .cooldown
                .allow(exchange, &signal.inst_id, signal.direction, cooldown)
                .await;
            if !allowed {
                tracing::debug!(
                    exchange = ?exchange,
                    symbol = %signal.inst_id,
                    direction = %signal.direction,
                    "sinyal dilewati (cooldown)"
                );
                continue;
            }

            tracing::info!(
                exchange = ?exchange,
                symbol = %signal.inst_id,
                direction = %signal.direction,
                score = signal.score,
                "sinyal terdeteksi"
            );

            if self.telegram.enabled() {
                if let Err(err) = self.telegram.send_html(&format_signal(&signal)).await {
                    tracing::warn!(error = %err, "gagal kirim Telegram");
                }
            }

            let _ = self.state.publish(signal.clone());
            emitted.push(signal);
        }

        emitted
    }

    /// Loop scanner utama dengan interval tetap.
    pub async fn run(self: Arc<Self>) {
        let period = Duration::from_secs(self.cfg.interval_secs.max(5));
        let mut ticker = tokio::time::interval(period);

        loop {
            ticker.tick().await;
            let signals = self.scan_once().await;
            tracing::info!(signals = signals.len(), "scan selesai");
        }
    }
}

/// Entry point scanner: mengembalikan handle yang bisa dijalankan sebagai task.
pub fn spawn_scanner(
    cfg: ScannerConfig,
    state: crate::server::AppState,
    telegram: TelegramClient,
) -> Arc<Scanner> {
    Arc::new(Scanner::new(cfg, state, telegram))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_symbol_for_exchange() {
        assert_eq!(symbol_for_exchange(Exchange::Okx, "BTC"), "BTC-USDT");
        assert_eq!(symbol_for_exchange(Exchange::Bybit, "BTC"), "BTCUSDT");
        assert_eq!(symbol_for_exchange(Exchange::BinanceFutures, "btcusdt"), "BTCUSDT");
        assert_eq!(symbol_for_exchange(Exchange::BinanceSpot, "ETH-USDT"), "ETHUSDT");
    }

    #[test]
    fn test_tf_for_exchange() {
        assert_eq!(tf_for_exchange(Exchange::Okx, "1h"), "1H");
        assert_eq!(tf_for_exchange(Exchange::Okx, "15m"), "15m");
        assert_eq!(tf_for_exchange(Exchange::Bybit, "4h"), "4h");
        assert_eq!(tf_for_exchange(Exchange::BinanceFutures, "4h"), "4h");
    }

    #[tokio::test]
    async fn test_cooldown_blocks_repeat() {
        let cooldown = Cooldown::default();
        let window = Duration::from_secs(60);
        assert!(cooldown.allow(Exchange::Okx, "BTC-USDT", Direction::Long, window).await);
        assert!(!cooldown.allow(Exchange::Okx, "BTC-USDT", Direction::Long, window).await);
        assert!(cooldown.allow(Exchange::Okx, "BTC-USDT", Direction::Short, window).await);
        assert!(cooldown.allow(Exchange::Bybit, "BTC-USDT", Direction::Long, window).await);
    }

    #[test]
    fn test_default_cooldown_is_30_minutes() {
        assert_eq!(ScannerConfig::default().cooldown_secs, 1800);
    }
}

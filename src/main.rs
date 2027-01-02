mod exchange;
mod indicators;
mod models;
mod scanner;
mod server;
mod telegram;

use std::net::SocketAddr;
use std::time::Duration;

use clap::Parser;
use tracing_subscriber::EnvFilter;

use crate::exchange::{BinanceExchange, BybitExchange, ExchangeClient, OkxExchange};
use crate::models::Exchange;
use crate::scanner::{analyze_mtf, spawn_scanner, symbol_for_exchange, ScannerConfig, BOT_VERSION};
use crate::telegram::TelegramClient;

#[derive(Parser, Debug)]
#[command(name = "okx-signal-bot", version = BOT_VERSION, about = "Multi-exchange MTF signal scanner")]
struct Cli {
    /// Port HTTP server (UI statis + health + SSE stream + MTF + journal)
    #[arg(long, default_value_t = 8080)]
    port: u16,

    /// Daftar simbol, pisahkan dengan koma (mis. BTC,ETH,SOL)
    #[arg(long, default_value = "BTC,ETH,SOL")]
    symbols: String,

    /// Timeframe entry
    #[arg(long, default_value = "15m")]
    timeframe: String,

    /// Interval scan dalam detik
    #[arg(long, default_value_t = 60)]
    interval_secs: u64,

    /// Cooldown anti-spam per (exchange, symbol, direction) dalam detik
    #[arg(long, default_value_t = scanner::DEFAULT_COOLDOWN_SECS)]
    cooldown_secs: u64,

    /// Skor konfluensi minimum (0-7)
    #[arg(long, default_value_t = 4)]
    min_score: i32,
}

#[tokio::main]
async fn main() -> anyhow::Result<()> {
    dotenvy::dotenv().ok();
    tracing_subscriber::fmt()
        .with_env_filter(
            EnvFilter::try_from_default_env().unwrap_or_else(|_| EnvFilter::new("info")),
        )
        .init();

    let cli = Cli::parse();
    let symbols = parse_symbols(&cli.symbols);

    let cfg = ScannerConfig {
        symbols: symbols.clone(),
        timeframe: cli.timeframe.clone(),
        interval_secs: cli.interval_secs,
        cooldown_secs: cli.cooldown_secs,
        min_score: cli.min_score,
        ..ScannerConfig::default()
    };

    let telegram = TelegramClient::from_env();
    let state = server::AppState::new();

    tracing::info!(
        version = BOT_VERSION,
        symbols = ?cfg.symbols,
        timeframe = %cfg.timeframe,
        interval_secs = cfg.interval_secs,
        cooldown_secs = cfg.cooldown_secs,
        telegram = telegram.enabled(),
        "okx-signal-bot start"
    );

    let scanner = spawn_scanner(cfg.clone(), state.clone(), telegram);
    tokio::spawn(async move { scanner.run().await });

    // Segarkan snapshot MTF (5m/15m/1h/4h) untuk endpoint `/api/mtf`.
    let mtf_state = state.clone();
    let mtf_symbols = cfg.symbols.clone();
    let mtf_interval = cfg.interval_secs.max(30);
    tokio::spawn(async move { mtf_refresh_loop(mtf_state, mtf_symbols, mtf_interval).await });

    let addr = SocketAddr::from(([0, 0, 0, 0], cli.port));
    server::start(state, addr).await
}

fn parse_symbols(raw: &str) -> Vec<String> {
    let symbols: Vec<String> = raw
        .split([',', ';'])
        .map(|s| s.trim().to_uppercase())
        .filter(|s| !s.is_empty())
        .collect();

    if symbols.is_empty() {
        ScannerConfig::default().symbols
    } else {
        symbols
    }
}

/// Slug nama exchange yang dipakai sebagai kunci `/api/mtf`.
fn exchange_slug(exchange: Exchange) -> &'static str {
    match exchange {
        Exchange::Okx => "okx",
        Exchange::Bybit => "bybit",
        Exchange::BinanceFutures | Exchange::BinanceSpot => "binance",
    }
}

/// Loop penyegar snapshot MTF per exchange x symbol ke `AppState`.
async fn mtf_refresh_loop(state: server::AppState, symbols: Vec<String>, interval_secs: u64) {
    let clients: Vec<(Exchange, Box<dyn ExchangeClient>)> = vec![
        (Exchange::Okx, Box::new(OkxExchange::new())),
        (Exchange::Bybit, Box::new(BybitExchange::new())),
        (
            Exchange::BinanceFutures,
            Box::new(BinanceExchange::new(Exchange::BinanceFutures)),
        ),
    ];

    let period = Duration::from_secs(interval_secs.max(30));
    let mut ticker = tokio::time::interval(period);

    loop {
        ticker.tick().await;
        for (exchange, client) in &clients {
            for symbol in &symbols {
                let native = symbol_for_exchange(*exchange, symbol);
                let rows = analyze_mtf(client.as_ref(), &native, 250).await;
                if !rows.is_empty() {
                    state.set_mtf(exchange_slug(*exchange), symbol, rows).await;
                }
            }
        }
    }
}

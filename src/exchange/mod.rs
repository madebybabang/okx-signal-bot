pub mod okx;
pub mod bybit;
pub mod binance;

use async_trait::async_trait;
use crate::models::{Exchange, Candle};

#[async_trait]
pub trait ExchangeClient: Send + Sync {
    fn exchange(&self) -> Exchange;
    async fn fetch_candles(&self, symbol: &str, timeframe: &str, limit: usize) -> anyhow::Result<Vec<Candle>>;
    async fn fetch_ticker_price(&self, symbol: &str) -> anyhow::Result<f64>;
}

pub use okx::OkxExchange;
pub use bybit::BybitExchange;
pub use binance::BinanceExchange;

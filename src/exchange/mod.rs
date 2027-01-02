pub mod okx;
pub mod bybit;
pub mod binance;

use async_trait::async_trait;
use crate::models::{Exchange, Candle};

#[async_trait]
pub trait ExchangeClient: Send + Sync {
    fn exchange(&self) -> Exchange;
    async fn fetch_candles(&self, symbol: &str, timeframe: &str, limit: usize) -> anyhow::Result<Vec<Candle>>;
}

pub use okx::OkxExchange;
pub use bybit::BybitExchange;
pub use binance::BinanceExchange;

use async_trait::async_trait;
use crate::models::{Exchange, Candle};
use super::ExchangeClient;
use reqwest::Client;
use serde_json::Value;

pub struct BinanceExchange {
    client: Client,
    exchange: Exchange,
}

impl BinanceExchange {
    pub fn new(exchange: Exchange) -> Self {
        Self {
            client: Client::new(),
            exchange,
        }
    }
}

#[async_trait]
impl ExchangeClient for BinanceExchange {
    fn exchange(&self) -> Exchange {
        self.exchange
    }

    async fn fetch_candles(&self, symbol: &str, timeframe: &str, limit: usize) -> anyhow::Result<Vec<Candle>> {
        let base_url = match self.exchange {
            Exchange::BinanceSpot => "https://api.binance.com/api/v3",
            _ => "https://fapi.binance.com/fapi/v1",
        };

        let url = format!(
            "{}/klines?symbol={}&interval={}&limit={}",
            base_url, symbol, timeframe, limit
        );

        let resp = self.client.get(&url).send().await?.json::<Value>().await?;

        let data = resp.as_array().ok_or_else(|| {
            if let Some(msg) = resp["msg"].as_str() {
                anyhow::anyhow!("Binance API error: {}", msg)
            } else {
                anyhow::anyhow!("Invalid Binance candles response data")
            }
        })?;

        let now_ms = chrono::Utc::now().timestamp_millis();
        let mut candles = Vec::new();

        for row in data {
            if let Some(arr) = row.as_array() {
                if arr.len() >= 7 {
                    let ts = arr[0].as_i64().or_else(|| arr[0].as_str().and_then(|s| s.parse::<i64>().ok())).unwrap_or(0);
                    let open = arr[1].as_str().unwrap_or("0").parse::<f64>().unwrap_or(0.0);
                    let high = arr[2].as_str().unwrap_or("0").parse::<f64>().unwrap_or(0.0);
                    let low = arr[3].as_str().unwrap_or("0").parse::<f64>().unwrap_or(0.0);
                    let close = arr[4].as_str().unwrap_or("0").parse::<f64>().unwrap_or(0.0);
                    let vol = arr[5].as_str().unwrap_or("0").parse::<f64>().unwrap_or(0.0);
                    let close_ts = arr[6].as_i64().or_else(|| arr[6].as_str().and_then(|s| s.parse::<i64>().ok())).unwrap_or(0);
                    let confirm = close_ts <= now_ms;

                    candles.push(Candle {
                        ts,
                        open,
                        high,
                        low,
                        close,
                        vol,
                        confirm,
                    });
                }
            }
        }

        // Urutkan candle ascending (lama ke baru)
        candles.sort_by_key(|c| c.ts);

        Ok(candles)
    }

    async fn fetch_ticker_price(&self, symbol: &str) -> anyhow::Result<f64> {
        let base_url = match self.exchange {
            Exchange::BinanceSpot => "https://api.binance.com/api/v3",
            _ => "https://fapi.binance.com/fapi/v1",
        };

        let url = format!(
            "{}/ticker/price?symbol={}",
            base_url, symbol
        );

        let resp = self.client.get(&url).send().await?.json::<Value>().await?;

        if let Some(price_str) = resp["price"].as_str() {
            let price = price_str.parse::<f64>()?;
            return Ok(price);
        }

        if let Some(msg) = resp["msg"].as_str() {
            anyhow::bail!("Binance API error: {}", msg);
        }

        anyhow::bail!("No ticker price found for symbol: {}", symbol)
    }
}

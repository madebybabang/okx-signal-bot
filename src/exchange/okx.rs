use async_trait::async_trait;
use crate::models::{Exchange, Candle};
use super::ExchangeClient;
use reqwest::Client;
use serde_json::Value;

pub struct OkxExchange {
    client: Client,
}

impl OkxExchange {
    pub fn new() -> Self {
        Self {
            client: Client::new(),
        }
    }
}

#[async_trait]
impl ExchangeClient for OkxExchange {
    fn exchange(&self) -> Exchange {
        Exchange::Okx
    }

    async fn fetch_candles(&self, symbol: &str, timeframe: &str, limit: usize) -> anyhow::Result<Vec<Candle>> {
        let url = format!(
            "https://www.okx.com/api/v5/market/candles?instId={}&bar={}&limit={}",
            symbol, timeframe, limit
        );
        let resp = self.client.get(&url).send().await?.json::<Value>().await?;

        if resp["code"].as_str() != Some("0") {
            anyhow::bail!("OKX API error: {}", resp["msg"].as_str().unwrap_or("unknown"));
        }

        let data = resp["data"].as_array().ok_or_else(|| anyhow::anyhow!("Invalid candles response data"))?;
        let mut candles = Vec::new();

        for row in data {
            if let Some(arr) = row.as_array() {
                if arr.len() >= 9 {
                    let ts = arr[0].as_str().unwrap_or("0").parse::<i64>().unwrap_or(0);
                    let open = arr[1].as_str().unwrap_or("0").parse::<f64>().unwrap_or(0.0);
                    let high = arr[2].as_str().unwrap_or("0").parse::<f64>().unwrap_or(0.0);
                    let low = arr[3].as_str().unwrap_or("0").parse::<f64>().unwrap_or(0.0);
                    let close = arr[4].as_str().unwrap_or("0").parse::<f64>().unwrap_or(0.0);
                    let vol = arr[5].as_str().unwrap_or("0").parse::<f64>().unwrap_or(0.0);
                    let confirm_str = arr[8].as_str().unwrap_or("0");
                    let confirm = confirm_str == "1";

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
        candles.reverse();

        Ok(candles)
    }

    async fn fetch_ticker_price(&self, symbol: &str) -> anyhow::Result<f64> {
        let url = format!(
            "https://www.okx.com/api/v5/market/ticker?instId={}",
            symbol
        );
        let resp = self.client.get(&url).send().await?.json::<Value>().await?;

        if resp["code"].as_str() != Some("0") {
            anyhow::bail!("OKX API error: {}", resp["msg"].as_str().unwrap_or("unknown"));
        }

        let data = resp["data"].as_array().ok_or_else(|| anyhow::anyhow!("Invalid ticker response data"))?;
        if let Some(item) = data.first() {
            let last_str = item["last"].as_str().ok_or_else(|| anyhow::anyhow!("Missing last price"))?;
            let price = last_str.parse::<f64>()?;
            return Ok(price);
        }

        anyhow::bail!("No ticker data found for symbol: {}", symbol)
    }
}

use async_trait::async_trait;
use crate::models::{Exchange, Candle};
use super::ExchangeClient;
use reqwest::Client;
use serde_json::Value;

pub struct BybitExchange {
    client: Client,
}

impl BybitExchange {
    pub fn new() -> Self {
        Self {
            client: Client::new(),
        }
    }
}

fn timeframe_to_interval(tf: &str) -> &str {
    match tf.to_lowercase().as_str() {
        "1m" => "1",
        "3m" => "3",
        "5m" => "5",
        "15m" => "15",
        "30m" => "30",
        "1h" | "1H" => "60",
        "2h" | "2H" => "120",
        "4h" | "4H" => "240",
        "6h" | "6H" => "360",
        "12h" | "12H" => "720",
        "1d" | "1D" => "D",
        _ => "15",
    }
}

fn timeframe_to_ms(tf: &str) -> i64 {
    match tf.to_lowercase().as_str() {
        "1m" => 60_000,
        "3m" => 180_000,
        "5m" => 300_000,
        "15m" => 900_000,
        "30m" => 1_800_000,
        "1h" | "1H" => 3_600_000,
        "2h" | "2H" => 7_200_000,
        "4h" | "4H" => 14_400_000,
        "6h" | "6H" => 21_600_000,
        "12h" | "12H" => 43_200_000,
        "1d" | "1D" => 86_400_000,
        _ => 900_000,
    }
}

#[async_trait]
impl ExchangeClient for BybitExchange {
    fn exchange(&self) -> Exchange {
        Exchange::Bybit
    }

    async fn fetch_candles(&self, symbol: &str, timeframe: &str, limit: usize) -> anyhow::Result<Vec<Candle>> {
        let interval = timeframe_to_interval(timeframe);
        let url = format!(
            "https://api.bybit.com/v5/market/kline?category=linear&symbol={}&interval={}&limit={}",
            symbol, interval, limit
        );
        let resp = self.client.get(&url).send().await?.json::<Value>().await?;

        if resp["retCode"].as_i64() != Some(0) {
            anyhow::bail!("Bybit API error: {}", resp["retMsg"].as_str().unwrap_or("unknown"));
        }

        let list = resp["result"]["list"].as_array().ok_or_else(|| anyhow::anyhow!("Invalid candles response list"))?;
        let mut candles = Vec::new();
        let now_ms = std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .unwrap_or_default()
            .as_millis() as i64;
        let bar_ms = timeframe_to_ms(timeframe);

        for row in list {
            if let Some(arr) = row.as_array() {
                if arr.len() >= 6 {
                    let ts = arr[0].as_str().unwrap_or("0").parse::<i64>().unwrap_or(0);
                    let open = arr[1].as_str().unwrap_or("0").parse::<f64>().unwrap_or(0.0);
                    let high = arr[2].as_str().unwrap_or("0").parse::<f64>().unwrap_or(0.0);
                    let low = arr[3].as_str().unwrap_or("0").parse::<f64>().unwrap_or(0.0);
                    let close = arr[4].as_str().unwrap_or("0").parse::<f64>().unwrap_or(0.0);
                    let vol = arr[5].as_str().unwrap_or("0").parse::<f64>().unwrap_or(0.0);
                    let confirm = (ts + bar_ms) <= now_ms;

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
            "https://api.bybit.com/v5/market/tickers?category=linear&symbol={}",
            symbol
        );
        let resp = self.client.get(&url).send().await?.json::<Value>().await?;

        if resp["retCode"].as_i64() != Some(0) {
            anyhow::bail!("Bybit API error: {}", resp["retMsg"].as_str().unwrap_or("unknown"));
        }

        let list = resp["result"]["list"].as_array().ok_or_else(|| anyhow::anyhow!("Invalid ticker response list"))?;
        if let Some(item) = list.first() {
            let last_str = item["lastPrice"].as_str().ok_or_else(|| anyhow::anyhow!("Missing lastPrice"))?;
            let price = last_str.parse::<f64>()?;
            return Ok(price);
        }

        anyhow::bail!("No ticker data found for symbol: {}", symbol)
    }
}

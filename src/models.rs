use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub enum Exchange {
    Okx,
    Bybit,
    BinanceFutures,
    BinanceSpot,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub enum Direction {
    Long,
    Short,
    Neutral,
}

impl std::fmt::Display for Direction {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Direction::Long => write!(f, "LONG"),
            Direction::Short => write!(f, "SHORT"),
            Direction::Neutral => write!(f, "NEUTRAL"),
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Candle {
    pub ts: i64,
    pub open: f64,
    pub high: f64,
    pub low: f64,
    pub close: f64,
    pub vol: f64,
    pub confirm: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct IndicatorSnapshot {
    pub timestamp: i64,
    pub close: f64,
    pub ema9: Option<f64>,
    pub ema21: Option<f64>,
    pub ema50: Option<f64>,
    pub ema200: Option<f64>,
    pub rsi14: Option<f64>,
    pub atr14: Option<f64>,
    pub adx14: Option<f64>,
    pub di_plus: Option<f64>,
    pub di_minus: Option<f64>,
    pub macd_line: Option<f64>,
    pub signal_line: Option<f64>,
    pub macd_hist: Option<f64>,
    pub vwap: f64,
    pub rvol: f64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ConfluenceResult {
    pub score: i32,
    pub direction: Direction,
    pub trend_bull: bool,
    pub trend_bear: bool,
    pub mtf_bull: bool,
    pub mtf_bear: bool,
    pub stack_bull: bool,
    pub stack_bear: bool,
    pub di_bull: bool,
    pub di_bear: bool,
    pub vwap_bull: bool,
    pub vwap_bear: bool,
    pub macd_bull: bool,
    pub macd_bear: bool,
    pub vol_strong: bool,
    pub adx_ok: bool,
    pub atr_ok: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct TradePlan {
    pub inst_id: String,
    pub timeframe: String,
    pub direction: Direction,
    pub entry1: f64,
    pub entry2: f64,
    pub avg_entry: f64,
    pub sl: f64,
    pub tp1: f64,
    pub tp2: f64,
    pub risk_reward: f64,
    pub sl_pct: f64,
    pub tp1_pct: f64,
    pub tp2_pct: f64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Signal {
    pub version: String,
    pub inst_id: String,
    pub bar: String,
    pub htf_bar: String,
    pub direction: Direction,
    pub score: i32,
    pub price: f64,
    pub entry1: f64,
    pub entry2: f64,
    pub avg_entry: f64,
    pub sl: f64,
    pub tp1: f64,
    pub tp2: f64,
    pub rsi: f64,
    pub adx: f64,
    pub rvol: f64,
    pub atr_pct: f64,
    pub funding_pct: Option<f64>,
    pub oi_usd: Option<f64>,
    pub opened_ts: i64,
    pub opened_wib: String,
    pub status: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct MtfRow {
    pub timeframe: String,
    pub close: f64,
    pub ema200: Option<f64>,
    pub bullish: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct JournalEntry {
    pub timestamp_wib: String,
    pub event: String,
    pub inst_id: String,
    pub timeframe: String,
    pub direction: String,
    pub score: i32,
    pub price: f64,
    pub entry1: f64,
    pub entry2: f64,
    pub avg_entry: f64,
    pub sl: f64,
    pub tp1: f64,
    pub tp2: f64,
    pub note: String,
}

use crate::models::{Candle, Direction, ConfluenceResult, TradePlan};

/// Calculates Exponential Moving Average (EMA).
pub fn calc_ema(values: &[f64], period: usize) -> Vec<Option<f64>> {
    let n = values.len();
    let mut out = vec![None; n];
    if n < period || period == 0 {
        return out;
    }
    let k = 2.0 / (period as f64 + 1.0);
    let sma: f64 = values[..period].iter().sum::<f64>() / period as f64;
    out[period - 1] = Some(sma);
    let mut curr_ema = sma;
    for i in period..n {
        curr_ema = values[i] * k + curr_ema * (1.0 - k);
        out[i] = Some(curr_ema);
    }
    out
}

/// Calculates Relative Strength Index (RSI) using Wilder's smoothing.
pub fn calc_rsi(values: &[f64], period: usize) -> Vec<Option<f64>> {
    let n = values.len();
    let mut out = vec![None; n];
    if period == 0 || n <= period {
        return out;
    }

    let mut gains = 0.0;
    let mut losses = 0.0;
    for i in 1..=period {
        let diff = values[i] - values[i - 1];
        if diff >= 0.0 {
            gains += diff;
        } else {
            losses -= diff;
        }
    }

    let mut avg_gain = gains / period as f64;
    let mut avg_loss = losses / period as f64;

    out[period] = Some(if avg_loss == 0.0 {
        100.0
    } else {
        100.0 - (100.0 / (1.0 + avg_gain / avg_loss))
    });

    for i in (period + 1)..n {
        let diff = values[i] - values[i - 1];
        let gain = if diff > 0.0 { diff } else { 0.0 };
        let loss = if diff < 0.0 { -diff } else { 0.0 };

        avg_gain = (avg_gain * (period as f64 - 1.0) + gain) / period as f64;
        avg_loss = (avg_loss * (period as f64 - 1.0) + loss) / period as f64;

        out[i] = Some(if avg_loss == 0.0 {
            100.0
        } else {
            100.0 - (100.0 / (1.0 + avg_gain / avg_loss))
        });
    }

    out
}

/// Calculates Average True Range (ATR) with Wilder's smoothing.
pub fn calc_atr(candles: &[Candle], period: usize) -> Vec<Option<f64>> {
    let n = candles.len();
    let mut out = vec![None; n];
    if n <= period || period == 0 {
        return out;
    }

    let mut tr_list = Vec::with_capacity(n);
    tr_list.push(candles[0].high - candles[0].low);

    for i in 1..n {
        let h = candles[i].high;
        let l = candles[i].low;
        let pc = candles[i - 1].close;
        let tr = (h - l).max((h - pc).abs()).max((l - pc).abs());
        tr_list.push(tr);
    }

    let initial_atr: f64 = tr_list[..period].iter().sum::<f64>() / period as f64;
    out[period - 1] = Some(initial_atr);
    let mut atr = initial_atr;

    for i in period..n {
        atr = (atr * (period as f64 - 1.0) + tr_list[i]) / period as f64;
        out[i] = Some(atr);
    }

    out
}

/// Calculates +DI, -DI, and ADX (14).
pub fn calc_dmi_adx(
    candles: &[Candle],
    period: usize,
) -> (Vec<Option<f64>>, Vec<Option<f64>>, Vec<Option<f64>>) {
    let n = candles.len();
    let mut di_plus_out = vec![None; n];
    let mut di_minus_out = vec![None; n];
    let mut adx_out = vec![None; n];

    if n <= period * 2 || period == 0 {
        return (di_plus_out, di_minus_out, adx_out);
    }

    let mut tr_list = Vec::with_capacity(n - 1);
    let mut dm_plus_list = Vec::with_capacity(n - 1);
    let mut dm_minus_list = Vec::with_capacity(n - 1);

    for i in 1..n {
        let h = candles[i].high;
        let l = candles[i].low;
        let ph = candles[i - 1].high;
        let pl = candles[i - 1].low;
        let pc = candles[i - 1].close;

        let tr = (h - l).max((h - pc).abs()).max((l - pc).abs());
        tr_list.push(tr);

        let up_move = h - ph;
        let down_move = pl - l;

        dm_plus_list.push(if up_move > down_move && up_move > 0.0 { up_move } else { 0.0 });
        dm_minus_list.push(if down_move > up_move && down_move > 0.0 { down_move } else { 0.0 });
    }

    let mut smooth_tr: f64 = tr_list[..period].iter().sum();
    let mut smooth_dm_plus: f64 = dm_plus_list[..period].iter().sum();
    let mut smooth_dm_minus: f64 = dm_minus_list[..period].iter().sum();

    let mut dx_list = Vec::new();

    for i in period..tr_list.len() {
        smooth_tr = smooth_tr - (smooth_tr / period as f64) + tr_list[i];
        smooth_dm_plus = smooth_dm_plus - (smooth_dm_plus / period as f64) + dm_plus_list[i];
        smooth_dm_minus = smooth_dm_minus - (smooth_dm_minus / period as f64) + dm_minus_list[i];

        let di_plus = if smooth_tr > 0.0 { (100.0 * smooth_dm_plus) / smooth_tr } else { 0.0 };
        let di_minus = if smooth_tr > 0.0 { (100.0 * smooth_dm_minus) / smooth_tr } else { 0.0 };
        let candle_idx = i + 1;

        di_plus_out[candle_idx] = Some(di_plus);
        di_minus_out[candle_idx] = Some(di_minus);

        let di_sum = di_plus + di_minus;
        let dx = if di_sum > 0.0 { (100.0 * (di_plus - di_minus).abs()) / di_sum } else { 0.0 };
        dx_list.push((candle_idx, dx));
    }

    if dx_list.len() >= period {
        let mut adx: f64 = dx_list[..period].iter().map(|x| x.1).sum::<f64>() / period as f64;
        adx_out[dx_list[period - 1].0] = Some(adx);

        for &(c_idx, curr_dx) in &dx_list[period..] {
            adx = (adx * (period as f64 - 1.0) + curr_dx) / period as f64;
            adx_out[c_idx] = Some(adx);
        }
    }

    (di_plus_out, di_minus_out, adx_out)
}

/// Calculates MACD line, signal line, and histogram.
pub fn calc_macd(
    values: &[f64],
    fast: usize,
    slow: usize,
    signal: usize,
) -> (Vec<Option<f64>>, Vec<Option<f64>>, Vec<Option<f64>>) {
    let n = values.len();
    let mut macd_line = vec![None; n];
    let mut signal_line = vec![None; n];
    let mut macd_hist = vec![None; n];

    let ema_fast = calc_ema(values, fast);
    let ema_slow = calc_ema(values, slow);

    let mut valid_indices = Vec::new();
    let mut valid_vals = Vec::new();

    for i in 0..n {
        if let (Some(ef), Some(es)) = (ema_fast[i], ema_slow[i]) {
            let m = ef - es;
            macd_line[i] = Some(m);
            valid_indices.push(i);
            valid_vals.push(m);
        }
    }

    if valid_vals.len() >= signal {
        let sig_ema = calc_ema(&valid_vals, signal);
        for (idx, s_val) in sig_ema.into_iter().enumerate() {
            let real_idx = valid_indices[idx];
            signal_line[real_idx] = s_val;
            if let (Some(m), Some(s)) = (macd_line[real_idx], s_val) {
                macd_hist[real_idx] = Some(m - s);
            }
        }
    }

    (macd_line, signal_line, macd_hist)
}

/// Calculates UTC daily session VWAP.
pub fn calc_vwap(candles: &[Candle]) -> f64 {
    if candles.is_empty() {
        return 0.0;
    }
    let mut cum_pv = 0.0;
    let mut cum_vol = 0.0;
    let mut last_day = -1i64;
    let mut last_val = candles.last().unwrap().close;

    for c in candles {
        let day = c.ts / 86400000;
        if day != last_day {
            last_day = day;
            cum_pv = 0.0;
            cum_vol = 0.0;
        }
        let hlc3 = (c.high + c.low + c.close) / 3.0;
        let vol = c.vol.max(0.00001);
        cum_pv += hlc3 * vol;
        cum_vol += vol;
        if cum_vol > 0.0 {
            last_val = cum_pv / cum_vol;
        }
    }
    last_val
}

/// Calculates Relative Volume (RVOL).
pub fn calc_rvol(volumes: &[f64], sma_period: usize) -> Vec<Option<f64>> {
    let sma = calc_ema(volumes, sma_period); // Or SMA, but bot.py uses vol_sma via calc_ema/calc_sma. Let's use SMA or EMA. Wait, bot.py uses calc_sma(volumes, 20). Let's implement simple SMA for volume SMA.
    let mut out = vec![None; volumes.len()];
    if volumes.len() < sma_period || sma_period == 0 {
        return out;
    }
    for i in (sma_period - 1)..volumes.len() {
        let window_sum: f64 = volumes[(i + 1 - sma_period)..=i].iter().sum();
        let vol_sma = window_sum / sma_period as f64;
        if vol_sma > 0.0 {
            out[i] = Some(volumes[i] / vol_sma);
        } else {
            out[i] = Some(0.0);
        }
    }
    out
}

/// Scores confluence (0-7) for given direction.
pub fn score_confluence(
    close: f64,
    ema200: Option<f64>,
    mtf_bull: bool,
    mtf_bear: bool,
    ema9: Option<f64>,
    ema21: Option<f64>,
    ema50: Option<f64>,
    adx: Option<f64>,
    di_plus: Option<f64>,
    di_minus: Option<f64>,
    vwap: f64,
    macd_line: Option<f64>,
    signal_line: Option<f64>,
    macd_hist: Option<f64>,
    prev_macd_hist: Option<f64>,
    rvol: f64,
    adx_min: f64,
    rvol_min: f64,
    atr_pct: f64,
    min_atr_pct: f64,
    direction: Direction,
) -> ConfluenceResult {
    let trend_bull = ema200.map_or(false, |e200| close > e200);
    let trend_bear = ema200.map_or(false, |e200| close < e200);

    let stack_bull = match (ema9, ema21, ema50) {
        (Some(e9), Some(e21), Some(e50)) => e9 > e21 && e21 > e50,
        _ => false,
    };
    let stack_bear = match (ema9, ema21, ema50) {
        (Some(e9), Some(e21), Some(e50)) => e9 < e21 && e21 < e50,
        _ => false,
    };

    let adx_val = adx.unwrap_or(0.0);
    let adx_ok = adx_val >= adx_min;

    let dip = di_plus.unwrap_or(0.0);
    let dim = di_minus.unwrap_or(0.0);
    let di_bull = adx_ok && (dip > dim);
    let di_bear = adx_ok && (dim > dip);

    let vwap_bull = close > vwap;
    let vwap_bear = close < vwap;

    let m_line = macd_line.unwrap_or(0.0);
    let s_line = signal_line.unwrap_or(0.0);
    let m_hist = macd_hist.unwrap_or(0.0);
    let p_m_hist = prev_macd_hist.unwrap_or(0.0);

    let macd_bull = (m_line > s_line) && (m_hist >= p_m_hist);
    let macd_bear = (m_line < s_line) && (m_hist <= p_m_hist);

    let vol_strong = rvol >= rvol_min;
    let atr_ok = atr_pct >= min_atr_pct;

    let score = match direction {
        Direction::Long => {
            (if trend_bull { 1 } else { 0 })
                + (if mtf_bull { 1 } else { 0 })
                + (if stack_bull { 1 } else { 0 })
                + (if di_bull { 1 } else { 0 })
                + (if vwap_bull { 1 } else { 0 })
                + (if macd_bull { 1 } else { 0 })
                + (if vol_strong { 1 } else { 0 })
        }
        Direction::Short => {
            (if trend_bear { 1 } else { 0 })
                + (if mtf_bear { 1 } else { 0 })
                + (if stack_bear { 1 } else { 0 })
                + (if di_bear { 1 } else { 0 })
                + (if vwap_bear { 1 } else { 0 })
                + (if macd_bear { 1 } else { 0 })
                + (if vol_strong { 1 } else { 0 })
        }
        Direction::Neutral => 0,
    };

    ConfluenceResult {
        score,
        direction,
        trend_bull,
        trend_bear,
        mtf_bull,
        mtf_bear,
        stack_bull,
        stack_bear,
        di_bull,
        di_bear,
        vwap_bull,
        vwap_bear,
        macd_bull,
        macd_bear,
        vol_strong,
        adx_ok,
        atr_ok,
    }
}

/// Builds trade plan with split Entry1/2, SL, TP1, TP2 based on ATR(14).
pub fn build_trade_plan(
    inst_id: &str,
    timeframe: &str,
    direction: Direction,
    close: f64,
    atr: f64,
    swing_low: f64,
    swing_high: f64,
) -> TradePlan {
    let e1_atr_mult = 0.25;
    let e2_atr_mult = 1.50;
    let sl_atr_mult = 1.50;
    let tp1_rr = 1.20;
    let tp2_rr = 2.20;

    let (entry1, entry2, avg_entry, sl, tp1, tp2);
    if direction == Direction::Long {
        let e1 = close - atr * e1_atr_mult;
        let e2 = close - atr * e2_atr_mult;
        let avg = (e1 + e2) / 2.0;
        let sl_raw = (swing_low - atr * 0.2).min(avg - atr * sl_atr_mult);
        let risk = (avg - sl_raw).max(atr * 0.8);
        let s = avg - risk;
        let t1 = avg + risk * tp1_rr;
        let t2 = avg + risk * tp2_rr;
        entry1 = e1;
        entry2 = e2;
        avg_entry = avg;
        sl = s;
        tp1 = t1;
        tp2 = t2;
    } else {
        let e1 = close + atr * e1_atr_mult;
        let e2 = close + atr * e2_atr_mult;
        let avg = (e1 + e2) / 2.0;
        let sl_raw = (swing_high + atr * 0.2).max(avg + atr * sl_atr_mult);
        let risk = (sl_raw - avg).max(atr * 0.8);
        let s = avg + risk;
        let t1 = avg - risk * tp1_rr;
        let t2 = avg - risk * tp2_rr;
        entry1 = e1;
        entry2 = e2;
        avg_entry = avg;
        sl = s;
        tp1 = t1;
        tp2 = t2;
    }

    let risk_reward = (tp1_rr + tp2_rr) / 2.0;
    let sl_pct = if avg_entry > 0.0 { ((avg_entry - sl).abs() / avg_entry) * 100.0 } else { 0.0 };
    let tp1_pct = if avg_entry > 0.0 { ((tp1 - avg_entry).abs() / avg_entry) * 100.0 } else { 0.0 };
    let tp2_pct = if avg_entry > 0.0 { ((tp2 - avg_entry).abs() / avg_entry) * 100.0 } else { 0.0 };

    TradePlan {
        inst_id: inst_id.to_string(),
        timeframe: timeframe.to_string(),
        direction,
        entry1,
        entry2,
        avg_entry,
        sl,
        tp1,
        tp2,
        risk_reward,
        sl_pct,
        tp1_pct,
        tp2_pct,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn sample_candles() -> Vec<Candle> {
        let mut candles = Vec::new();
        let base_ts = 1700000000000_i64;
        let mut price = 100.0;
        for i in 0..250 {
            price += (i as f64 % 5.0) - 2.0;
            candles.push(Candle {
                ts: base_ts + i * 900000,
                open: price - 0.5,
                high: price + 1.5,
                low: price - 1.5,
                close: price,
                vol: 1000.0 + (i as f64 * 10.0),
                confirm: true,
            });
        }
        candles
    }

    #[test]
    fn test_calc_ema() {
        let values: Vec<f64> = (1..=300).map(|i| i as f64).collect();
        let ema9 = calc_ema(&values, 9);
        assert_eq!(ema9.len(), 300);
        assert!(ema9[0].is_none());
        assert!(ema9[8].is_some());
    }

    #[test]
    fn test_calc_rsi() {
        let values: Vec<f64> = vec![44.0, 45.0, 43.0, 46.0, 48.0, 47.0, 50.0, 52.0, 51.0, 53.0, 55.0, 54.0, 56.0, 58.0, 60.0];
        let rsi = calc_rsi(&values, 9);
        assert_eq!(rsi.len(), values.len());
        assert!(rsi[9].is_some());
    }

    #[test]
    fn test_calc_atr() {
        let candles = sample_candles();
        let atr = calc_atr(&candles, 14);
        assert_eq!(atr.len(), candles.len());
        assert!(atr[13].is_some());
    }

    #[test]
    fn test_calc_dmi_adx() {
        let candles = sample_candles();
        let (di_p, di_m, adx) = calc_dmi_adx(&candles, 14);
        assert_eq!(di_p.len(), candles.len());
        assert_eq!(di_m.len(), candles.len());
        assert_eq!(adx.len(), candles.len());
    }

    #[test]
    fn test_calc_macd() {
        let values: Vec<f64> = (1..=100).map(|i| i as f64).collect();
        let (m, s, h) = calc_macd(&values, 12, 26, 9);
        assert_eq!(m.len(), 100);
        assert_eq!(s.len(), 100);
        assert_eq!(h.len(), 100);
    }

    #[test]
    fn test_calc_vwap_and_rvol() {
        let candles = sample_candles();
        let vwap = calc_vwap(&candles);
        assert!(vwap > 0.0);

        let volumes: Vec<f64> = candles.iter().map(|c| c.vol).collect();
        let rvol = calc_rvol(&volumes, 20);
        assert_eq!(rvol.len(), candles.len());
        assert!(rvol[19].is_some());
    }

    #[test]
    fn test_score_confluence() {
        let res = score_confluence(
            110.0,
            Some(100.0),
            true,
            false,
            Some(108.0),
            Some(105.0),
            Some(102.0),
            Some(25.0),
            Some(30.0),
            Some(15.0),
            105.0,
            Some(1.5),
            Some(1.0),
            Some(0.5),
            Some(0.3),
            1.5,
            18.0,
            1.15,
            1.0,
            0.0,
            Direction::Long,
        );
        assert_eq!(res.score, 7);
        assert_eq!(res.direction, Direction::Long);
    }

    #[test]
    fn test_build_trade_plan() {
        let plan = build_trade_plan(
            "BTC-USDT",
            "15m",
            Direction::Long,
            50000.0,
            500.0,
            49000.0,
            51000.0,
        );
        assert_eq!(plan.inst_id, "BTC-USDT");
        assert_eq!(plan.direction, Direction::Long);
        assert!(plan.entry1 < 50000.0);
        assert!(plan.sl < plan.avg_entry);
        assert!(plan.tp1 > plan.avg_entry);
        assert!(plan.tp2 > plan.tp1);
    }
}

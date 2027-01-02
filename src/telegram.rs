use crate::models::{Direction, Signal};
use reqwest::Client;
use serde_json::json;

const TELEGRAM_API: &str = "https://api.telegram.org";

/// Klien Telegram sederhana berbasis `reqwest` dengan format pesan HTML.
#[derive(Clone)]
pub struct TelegramClient {
    client: Client,
    token: String,
    chat_id: String,
}

impl TelegramClient {
    /// Ambil `TELEGRAM_BOT_TOKEN` & `TELEGRAM_CHAT_ID` dari `.env` / environment.
    pub fn from_env() -> Self {
        let token = std::env::var("TELEGRAM_BOT_TOKEN")
            .unwrap_or_default()
            .trim()
            .to_string();
        let chat_id = std::env::var("TELEGRAM_CHAT_ID")
            .unwrap_or_default()
            .trim()
            .to_string();
        Self {
            client: Client::new(),
            token,
            chat_id,
        }
    }

    /// Nonaktif jika token atau chat id kosong.
    pub fn enabled(&self) -> bool {
        !self.token.is_empty() && !self.chat_id.is_empty()
    }

    /// Kirim pesan HTML. Mengembalikan `Ok(false)` (no-op) jika Telegram belum dikonfigurasi.
    pub async fn send_html(&self, text: &str) -> anyhow::Result<bool> {
        if !self.enabled() {
            return Ok(false);
        }

        let url = format!("{}/bot{}/sendMessage", TELEGRAM_API, self.token);
        let resp = self
            .client
            .post(&url)
            .json(&json!({
                "chat_id": self.chat_id,
                "text": text,
                "parse_mode": "HTML",
                "disable_web_page_preview": true,
            }))
            .send()
            .await?;

        if !resp.status().is_success() {
            anyhow::bail!(
                "Telegram HTTP {}: {}",
                resp.status(),
                resp.text().await.unwrap_or_default()
            );
        }

        let body: serde_json::Value = resp.json().await?;
        if body["ok"].as_bool() != Some(true) {
            anyhow::bail!(
                "Telegram API error: {}",
                body["description"].as_str().unwrap_or("unknown")
            );
        }

        Ok(true)
    }
}

/// Escape karakter khusus yang dilarang Telegram parse_mode=HTML.
pub fn escape_html(input: &str) -> String {
    input
        .replace('&', "&amp;")
        .replace('<', "&lt;")
        .replace('>', "&gt;")
}

/// Format angka tanpa nol ekor yang tidak perlu.
pub fn fmt_num(value: f64) -> String {
    if !value.is_finite() {
        return "0".to_string();
    }
    let text = format!("{:.6}", value);
    let trimmed = text.trim_end_matches('0').trim_end_matches('.');
    if trimmed.is_empty() || trimmed == "-" {
        "0".to_string()
    } else {
        trimmed.to_string()
    }
}

/// Susun pesan HTML dari sebuah `Signal`.
pub fn format_signal(sig: &Signal) -> String {
    let (icon, dir) = match sig.direction {
        Direction::Long => ("🟢", "LONG"),
        Direction::Short => ("🔴", "SHORT"),
        Direction::Neutral => ("⚪", "NEUTRAL"),
    };

    let mut lines = vec![
        format!(
            "{} <b>{}</b> {} <i>{}</i>",
            icon,
            escape_html(&sig.inst_id),
            dir,
            escape_html(&sig.bar)
        ),
        format!("Score: <b>{}</b> | Harga: <code>{}</code>", sig.score, fmt_num(sig.price)),
        String::new(),
        format!("Entry1: <code>{}</code>", fmt_num(sig.entry1)),
        format!("Entry2: <code>{}</code>", fmt_num(sig.entry2)),
        format!("Avg: <code>{}</code>", fmt_num(sig.avg_entry)),
        format!("SL: <code>{}</code>", fmt_num(sig.sl)),
        format!("TP1: <code>{}</code>", fmt_num(sig.tp1)),
        format!("TP2: <code>{}</code>", fmt_num(sig.tp2)),
        String::new(),
        format!(
            "RSI {} | ADX {} | RVOL {} | ATR {}%",
            fmt_num(sig.rsi),
            fmt_num(sig.adx),
            fmt_num(sig.rvol),
            fmt_num(sig.atr_pct)
        ),
        format!("Waktu: {}", escape_html(&sig.opened_wib)),
    ];

    if let Some(funding) = sig.funding_pct {
        lines.push(format!("Funding: {}%", fmt_num(funding)));
    }
    if let Some(oi) = sig.oi_usd {
        lines.push(format!("OI: ${}", fmt_num(oi)));
    }

    lines.join("\n")
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_escape_html() {
        assert_eq!(escape_html("a<b>&c"), "a&lt;b&gt;&amp;c");
    }

    #[test]
    fn test_fmt_num() {
        assert_eq!(fmt_num(50000.0), "50000");
        assert_eq!(fmt_num(1.5), "1.5");
        assert_eq!(fmt_num(f64::NAN), "0");
    }

    #[test]
    fn test_client_disabled_without_env() {
        let client = TelegramClient {
            client: Client::new(),
            token: String::new(),
            chat_id: String::new(),
        };
        assert!(!client.enabled());
    }
}

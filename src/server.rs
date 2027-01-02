use std::collections::HashMap;
use std::convert::Infallible;
use std::net::SocketAddr;
use std::path::{Path, PathBuf};
use std::sync::Arc;

use axum::extract::{Query, State};
use axum::http::StatusCode;
use axum::response::sse::{Event, KeepAlive, Sse};
use axum::response::IntoResponse;
use axum::routing::get;
use axum::{Json, Router};
use futures::StreamExt;
use serde::Deserialize;
use tokio::sync::{broadcast, RwLock};
use tokio_stream::wrappers::BroadcastStream;
use tower_http::cors::CorsLayer;
use tower_http::services::ServeDir;

use crate::models::{JournalEntry, MtfRow, Signal};

const JOURNAL_PATH: &str = "data/journal.json";

#[derive(Clone)]
pub struct AppState {
    sender: broadcast::Sender<Signal>,
    mtf: Arc<RwLock<HashMap<String, Vec<MtfRow>>>>,
    journal_path: PathBuf,
}

impl AppState {
    pub fn new() -> Self {
        let (sender, _) = broadcast::channel(256);
        Self {
            sender,
            mtf: Arc::new(RwLock::new(HashMap::new())),
            journal_path: PathBuf::from(JOURNAL_PATH),
        }
    }

    pub fn publish(&self, signal: Signal) -> Result<usize, broadcast::error::SendError<Signal>> {
        self.sender.send(signal)
    }

    /// Simpan snapshot MTF untuk satu `exchange` + `symbol`.
    pub async fn set_mtf(&self, exchange: &str, symbol: &str, rows: Vec<MtfRow>) {
        self.mtf
            .write()
            .await
            .insert(mtf_key(exchange, symbol), rows);
    }
}

/// Normalisasi simbol ke base asset (mis. `BTC-USDT-SWAP`, `BTCUSDT` -> `BTC`)
/// agar kunci MTF konsisten antara snapshot backend dan query frontend.
fn base_asset(symbol: &str) -> String {
    let upper = symbol.trim().to_uppercase();
    let stripped = upper
        .replace("-SWAP", "")
        .replace("SWAP", "")
        .replace("-USDT", "")
        .replace("/USDT", "")
        .replace("USDT", "")
        .replace('-', "");
    if stripped.is_empty() {
        upper
    } else {
        stripped
    }
}

fn mtf_key(exchange: &str, symbol: &str) -> String {
    format!("{}:{}", exchange.to_lowercase(), base_asset(symbol))
}

#[derive(Debug, Deserialize)]
struct MtfQuery {
    exchange: Option<String>,
    symbol: Option<String>,
}

async fn mtf_handler(
    State(state): State<AppState>,
    Query(q): Query<MtfQuery>,
) -> Json<Vec<MtfRow>> {
    let rows = match (q.exchange, q.symbol) {
        (Some(exchange), Some(symbol)) => state
            .mtf
            .read()
            .await
            .get(&mtf_key(&exchange, &symbol))
            .cloned()
            .unwrap_or_default(),
        _ => Vec::new(),
    };
    Json(rows)
}

async fn health() -> Json<serde_json::Value> {
    Json(serde_json::json!({
        "status": "ok",
        "version": env!("CARGO_PKG_VERSION"),
    }))
}

async fn stream_handler(
    State(state): State<AppState>,
) -> Sse<impl futures::Stream<Item = Result<Event, Infallible>>> {
    let rx = state.sender.subscribe();
    let stream = BroadcastStream::new(rx).filter_map(|msg| async move {
        match msg {
            Ok(signal) => {
                let data = serde_json::to_string(&signal).unwrap_or_default();
                Some(Ok(Event::default().event("signal").data(data)))
            }
            Err(_) => None,
        }
    });
    Sse::new(stream).keep_alive(KeepAlive::default())
}

async fn read_journal(path: &Path) -> Vec<JournalEntry> {
    match tokio::fs::read_to_string(path).await {
        Ok(raw) if !raw.trim().is_empty() => serde_json::from_str(&raw).unwrap_or_default(),
        _ => Vec::new(),
    }
}

async fn journal_list(State(state): State<AppState>) -> Json<Vec<JournalEntry>> {
    Json(read_journal(&state.journal_path).await)
}

async fn journal_append(
    State(state): State<AppState>,
    Json(entry): Json<JournalEntry>,
) -> Result<impl IntoResponse, (StatusCode, String)> {
    let mut entries = read_journal(&state.journal_path).await;
    entries.push(entry.clone());

    if let Some(parent) = state.journal_path.parent() {
        tokio::fs::create_dir_all(parent)
            .await
            .map_err(|e| (StatusCode::INTERNAL_SERVER_ERROR, e.to_string()))?;
    }

    let raw = serde_json::to_string_pretty(&entries)
        .map_err(|e| (StatusCode::INTERNAL_SERVER_ERROR, e.to_string()))?;
    tokio::fs::write(&state.journal_path, raw)
        .await
        .map_err(|e| (StatusCode::INTERNAL_SERVER_ERROR, e.to_string()))?;

    Ok((StatusCode::CREATED, Json(entry)))
}

pub fn router(state: AppState, static_dir: impl AsRef<Path>) -> Router {
    let serve_dir = ServeDir::new(static_dir).append_index_html_on_directories(true);

    Router::new()
        .route("/api/health", get(health))
        .route("/api/stream", get(stream_handler))
        .route("/api/mtf", get(mtf_handler))
        .route("/api/journal", get(journal_list).post(journal_append))
        .fallback_service(serve_dir)
        .layer(CorsLayer::permissive())
        .with_state(state)
}

pub async fn start(state: AppState, addr: SocketAddr) -> anyhow::Result<()> {
    let app = router(state, ".");
    let listener = tokio::net::TcpListener::bind(addr).await?;
    println!("server listening on http://{}", listener.local_addr()?);
    axum::serve(listener, app).await?;
    Ok(())
}

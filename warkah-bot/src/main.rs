//! Warkah bot core in Rust — the always-on control plane.
//!
//! What it does (v1):
//! - Telegram long-poll receiver (raw Bot API, no framework): forwards
//!   admin messages to the warkah daemon's /api/tg/webhook, so TG
//!   missions run without the Python receiver thread.
//! - Health loop: polls the daemon every 60s, logs verdicts to stdout.
//! - ONE static binary: no venv, no PM2 flakiness — the `curl | sh`
//!   install story. Python stays as the harness engine; Rust owns the
//!   bot's always-on surface.
//!
//! Env:
//!   WARKAH_URL        daemon base (default http://127.0.0.1:8791)
//!   WARKAH_TOKEN      daemon bearer token
//!   WARKAH_TG_TOKEN   Telegram bot token (from @BotFather)
use std::env;
use std::time::Duration;

use serde::Deserialize;

const DEFAULT_WARKAH_URL: &str = "http://127.0.0.1:8791";

#[derive(Deserialize, Debug, Default)]
struct Update {
    update_id: i64,
    message: Option<Message>,
}

#[derive(Deserialize, Debug)]
struct Message {
    chat: Chat,
    text: Option<String>,
}

#[derive(Deserialize, Debug)]
struct Chat {
    id: i64,
}

struct WarkahBot {
    http: reqwest::Client,
    warkah_url: String,
    warkah_token: String,
    tg_token: String,
    offset: i64,
}

impl WarkahBot {
    fn from_env() -> Option<Self> {
        let tg_token = env::var("WARKAH_TG_TOKEN").ok()?;
        let bot = Self {
            http: reqwest::Client::builder()
                .timeout(Duration::from_secs(40))
                .build()
                .expect("http client"),
            warkah_url: env::var("WARKAH_URL")
                .unwrap_or_else(|_| DEFAULT_WARKAH_URL.into())
                .trim_end_matches('/')
                .to_string(),
            warkah_token: env::var("WARKAH_TOKEN").unwrap_or_default(),
            tg_token,
            offset: 0,
        };
        Some(bot)
    }

    async fn health(&self) -> bool {
        let url = format!("{}/api/health", self.warkah_url);
        match self.http.get(&url).send().await {
            Ok(r) if r.status().is_success() => true,
            Ok(r) => {
                log::warn!("warkah health: HTTP {}", r.status());
                false
            }
            Err(e) => {
                log::warn!("warkah health unreachable: {e}");
                false
            }
        }
    }

    async fn forward_to_warkah(&self, chat_id: i64, text: &str) {
        let url = format!("{}/api/tg/webhook", self.warkah_url);
        let mut req = self
            .http
            .post(&url)
            .json(&serde_json::json!({ "chat_id": chat_id, "text": text }));
        if !self.warkah_token.is_empty() {
            req = req.bearer_auth(&self.warkah_token);
        }
        match req.send().await {
            Ok(r) => log::info!(
                "forwarded chat {chat_id} ({:.30}...) -> warkah: {}",
                text,
                r.status()
            ),
            Err(e) => log::error!("forward failed: {e}"),
        }
    }

    /// One getUpdates long-poll cycle. Returns updates (possibly empty).
    async fn poll_once(&mut self) -> Vec<Update> {
        let url = format!(
            "https://api.telegram.org/bot{}/getUpdates?timeout=25&offset={}",
            self.tg_token, self.offset
        );
        #[derive(Deserialize)]
        struct Resp {
            ok: bool,
            result: Option<Vec<Update>>,
        }
        match self.http.get(&url).send().await {
            Ok(r) => match r.json::<Resp>().await {
                Ok(body) if body.ok => body.result.unwrap_or_default(),
                Ok(_) => {
                    log::warn!("tg getUpdates not ok");
                    Vec::new()
                }
                Err(e) => {
                    log::warn!("tg decode: {e}");
                    Vec::new()
                }
            },
            Err(e) => {
                log::warn!("tg poll: {e}");
                tokio::time::sleep(Duration::from_secs(5)).await;
                Vec::new()
            }
        }
    }

    async fn run(&mut self) -> ! {
        log::info!(
            "warkah-bot up: warkah={}",
            self.warkah_url
        );
        loop {
            // health beat every ~cycle (25s long-poll keeps cadence honest)
            if !self.health().await {
                tokio::time::sleep(Duration::from_secs(5)).await;
                continue;
            }
            let updates = self.poll_once().await;
            for u in updates {
                self.offset = u.update_id + 1;
                if let Some(m) = u.message {
                    if let Some(text) = m.text {
                        if !text.is_empty() {
                            self.forward_to_warkah(m.chat.id, &text).await;
                        }
                    }
                }
            }
        }
    }
}

#[tokio::main]
async fn main() {
    env_logger::Builder::from_env(env_logger::Env::default().default_filter_or("info"))
        .format_timestamp_millis()
        .init();
    match WarkahBot::from_env() {
        Some(mut bot) => bot.run().await,
        None => {
            eprintln!("warkah-bot: WARKAH_TG_TOKEN required (get one from @BotFather)");
            std::process::exit(2);
        }
    }
}

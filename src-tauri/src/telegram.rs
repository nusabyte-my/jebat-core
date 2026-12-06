//! Telegram gateway: long-polls the Bot API and forwards allowed messages to
//! the local JEBAT runtime, replying with the answer.
//!
//! Allowlist first (OpenClaw's lesson): a chat is only served when its id or
//! username is explicitly allowed. An empty allowlist serves nobody.

use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Arc;
use std::time::Duration;

use serde::Deserialize;
use serde_json::Value;

use crate::rpc::RpcClient;

#[derive(Debug, Deserialize)]
struct Updates {
    ok: bool,
    result: Vec<Update>,
}

#[derive(Debug, Deserialize)]
struct Update {
    update_id: i64,
    message: Option<TgMessage>,
}

#[derive(Debug, Deserialize)]
struct TgMessage {
    chat: TgChat,
    from: Option<TgUser>,
    text: Option<String>,
}

#[derive(Debug, Deserialize)]
struct TgChat {
    id: i64,
}

#[derive(Debug, Deserialize)]
struct TgUser {
    username: Option<String>,
}

fn allowed(chat_id: i64, username: Option<&str>, allowlist: &[String]) -> bool {
    let id = chat_id.to_string();
    allowlist.iter().any(|entry| {
        let e = entry.trim().trim_start_matches('@').to_lowercase();
        !e.is_empty()
            && (e == id || username.map(|u| u.to_lowercase() == e).unwrap_or(false))
    })
}

async fn send_message(
    client: &reqwest::Client,
    token: &str,
    chat_id: i64,
    text: &str,
) -> Result<(), String> {
    // Telegram caps messages at 4096 chars.
    let chunk: String = text.chars().take(4000).collect();
    client
        .post(format!("https://api.telegram.org/bot{token}/sendMessage"))
        .json(&serde_json::json!({ "chat_id": chat_id, "text": chunk }))
        .send()
        .await
        .map_err(|e| e.to_string())?
        .error_for_status()
        .map_err(|e| e.to_string())?;
    Ok(())
}

/// Spawn the poller. `stop` is flipped by telegram_stop.
pub fn spawn(
    token: String,
    allowlist: Vec<String>,
    rpc: Arc<RpcClient>,
    stop: Arc<AtomicBool>,
) {
    std::thread::spawn(move || {
        let rt = tokio::runtime::Builder::new_current_thread()
            .enable_all()
            .build();
        let Ok(rt) = rt else { return };
        rt.block_on(async move {
            let http = match reqwest::Client::builder()
                .timeout(Duration::from_secs(45))
                .build()
            {
                Ok(c) => c,
                Err(_) => return,
            };
            let mut offset: i64 = 0;
            while !stop.load(Ordering::Relaxed) {
                let res = http
                    .get(format!(
                        "https://api.telegram.org/bot{token}/getUpdates?offset={offset}&timeout=25&allowed_updates=%5B%22message%22%5D"
                    ))
                    .send()
                    .await;
                let Ok(res) = res else {
                    std::thread::sleep(Duration::from_secs(5));
                    continue;
                };
                let Ok(updates) = res.json::<Updates>().await else {
                    std::thread::sleep(Duration::from_secs(5));
                    continue;
                };
                if !updates.ok {
                    std::thread::sleep(Duration::from_secs(5));
                    continue;
                }
                for update in updates.result {
                    offset = update.update_id + 1;
                    let Some(msg) = update.message else { continue };
                    let Some(text) = msg.text else { continue };
                    let text: String = text;
                    let username = msg.from.as_ref().and_then(|u| u.username.as_deref());
                    if !allowed(msg.chat.id, username, &allowlist) {
                        let _ = send_message(
                            &http,
                            &token,
                            msg.chat.id,
                            "this chat is not on JEBAT's allowlist.",
                        )
                        .await;
                        continue;
                    }
                    let answer = match rpc.prompt(&text).await {
                        Ok(v) => v
                            .get("text")
                            .and_then(|t| t.as_str())
                            .unwrap_or("(empty answer)")
                            .to_string(),
                        Err(e) => format!("runtime error: {e}"),
                    };
                    let _ = send_message(&http, &token, msg.chat.id, &answer).await;
                }
            }
        });
    });
}

/// Cheap health probe: is the token valid?
pub async fn probe(token: &str) -> Result<Value, String> {
    let http = reqwest::Client::new();
    let res = http
        .get(format!("https://api.telegram.org/bot{token}/getMe"))
        .send()
        .await
        .map_err(|e| e.to_string())?;
    let body: Value = res.json().await.map_err(|e| e.to_string())?;
    if body.get("ok").and_then(|v| v.as_bool()) == Some(true) {
        Ok(body.get("result").cloned().unwrap_or(Value::Null))
    } else {
        Err(body
            .get("description")
            .and_then(|d| d.as_str())
            .unwrap_or("invalid token")
            .to_string())
    }
}
